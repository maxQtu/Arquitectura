# SPDX-License-Identifier: GPL-3.0-or-later
"""Guide visibility and independent object-snap policy for IngeCAD 0.8.0.

Visibility is the native DXF layer on/off property (undoable and persistent).
The snap switch is session-only and scoped to top-level model guides.
No CAD geometry or global OSNAP settings are changed by the snap switch.
"""
from __future__ import annotations
from .textos import _t

from functools import wraps
from core.layers import LayerPropertyCommand
from .actions import _check_modelspace
from .helplines import (HELP_LAYER, HELP_LAYERS, is_help_entity, canonical_help_layer,
                        existing_help_layers, visible_help_layers, layer_visible)

_MANAGED = "_arq_guide_snap_managed"
_ENABLED = "_arq_guide_snap_enabled"
_POLICY = "_arq_guide_snap_filtered"


def help_layer_visible(document):
    names = existing_help_layers(document)
    return not names or any(layer_visible(document, name) for name in names)


def help_snap_enabled(document):
    return bool(getattr(document, _ENABLED, True))


def help_snap_effective(document):
    return help_snap_enabled(document) and help_layer_visible(document)


def _engine_model_space(engine):
    # SnapEngine also builds independent paper/block and through-viewport
    # engines. Only touch the actual model-space geometry, not block members.
    space = engine._space
    if space is None:
        return getattr(engine.document, "space_name", "Model") == "Model"
    return space.block_record_handle == engine.document.doc.modelspace().block_record_handle


def _filtered(engine):
    document = engine.document
    if not getattr(document, _MANAGED, False) or not _engine_model_space(engine):
        return frozenset()
    from .plant_references import FAMILIES
    guide = (frozenset(HELP_LAYERS) if not help_snap_enabled(document)
             else frozenset(HELP_LAYERS) - visible_help_layers(document))
    # Four reserved auxiliary layers; do not scan the model per cursor event.
    refs = frozenset(name for name,_,_ in FAMILIES.values()
                     if not layer_visible(document,name))
    return guide | refs


def _managed_layer(entity):
    if is_help_entity(entity):return canonical_help_layer(entity.dxf.layer)
    from .plant_references import FAMILIES
    name=entity.dxf.get('layer','0').casefold()
    return next((layer for layer,_,_ in FAMILIES.values() if layer.casefold()==name),None)


def _guide_in(entity, layers):
    return _managed_layer(entity) in layers


def install_guide_snap_policy(document):
    """Install a scoped compatibility adapter once, including cache warmers.

    The native engine has no per-entity snap exclusion API. Its public
    remove/add cache methods let us exclude guides *before* candidate ranking
    (including intersections, perpendicular, EXT, PAR and point tracking).
    Patch only the class methods necessary to cover asynchronously rebuilt
    and incrementally updated engines; unmanaged documents remain native.
    No model scan on ordinary mouse motion: on a policy change, patch only
    the guide rows of an otherwise valid cache. Normal host invalidation
    still triggers its normal rebuild. The query guard also corrects a stale
    warmed cache.
    """
    from core.snap import SnapEngine
    setattr(document, _MANAGED, True)
    if getattr(SnapEngine, "_arq_guide_policy_installed", False):
        return
    old_build = SnapEngine._build
    old_add = SnapEngine.add_entities

    @wraps(old_build)
    def build(engine, *args, **kwargs):
        filtered = _filtered(engine)
        result = old_build(engine, *args, **kwargs)
        if filtered:
            space = engine._space if engine._space is not None else engine.document.modelspace()
            engine.remove_handles([e.dxf.handle for e in space if _guide_in(e, filtered)])
        setattr(engine, _POLICY, filtered)
        return result

    @wraps(old_add)
    def add(engine, entities):
        filtered = _filtered(engine)
        if filtered != getattr(engine, _POLICY, frozenset()):
            engine.invalidate()
        if filtered:
            owner = engine.document.doc.modelspace().block_record_handle
            entities = [e for e in entities if not (_guide_in(e, filtered)
                        and e.dxf.get("owner") == owner)]
        return old_add(engine, entities)

    def query_guard(original):
        @wraps(original)
        def query(engine, *args, **kwargs):
            filtered = _filtered(engine)
            if not engine._dirty and filtered != getattr(engine, _POLICY, frozenset()):
                if _engine_model_space(engine):
                    # No edit has occurred: keep the ordinary geometry arrays
                    # and change only guide rows. An async warmer from before
                    # the toggle is corrected by this same route.
                    space = engine._space if engine._space is not None else engine.document.modelspace()
                    old = getattr(engine, _POLICY, frozenset())
                    exclude, restore = filtered - old, old - filtered
                    removed, added = [], []
                    for entity in space:
                        name = _managed_layer(entity)
                        if name is None:continue
                        if name in exclude:
                            removed.append(entity.dxf.handle)
                        elif name in restore:
                            added.append(entity)
                    if removed:
                        engine.remove_handles(removed)
                    if added:
                        old_add(engine, added)
                    setattr(engine, _POLICY, filtered)
                else:
                    engine.invalidate()
            return original(engine, *args, **kwargs)
        return query

    SnapEngine._build = build
    SnapEngine.add_entities = add
    for name in ("find", "line_direction", "extension_source"):
        setattr(SnapEngine, name, query_guard(getattr(SnapEngine, name)))
    SnapEngine._arq_guide_policy_installed = True


def _clear_active_snap(ctx):
    controller = getattr(ctx.host, "tools", None)
    if controller is not None:
        clear = getattr(controller, "clear_tracking", None)
        if callable(clear):
            clear()
        controller.snap_hit = None
        reset = getattr(controller, "reset_pick_cycle", None)
        if callable(reset):
            reset()
    viewport = getattr(ctx.host, "viewport", None)
    if viewport is not None:
        viewport.update()


class HelpLayerVisibilityCommand(LayerPropertyCommand):
    """Use native layer history; request a fresh scene for styled guides."""
    name = "Visibilidad de las lineas de ayuda"
    needs_regen = True
    touches_blocks = False

    def __init__(self, visible, name=HELP_LAYER):
        name = canonical_help_layer(name)
        if name is None:
            raise ValueError("Grupo de líneas de ayuda desconocido.")
        super().__init__(name, "on", bool(visible))


def set_group_visibility(ctx, changes):
    """Apply existing, non-frozen layers in a single native history step."""
    from core.commands import CompositeCommand
    document = ctx.document
    _check_modelspace(document)
    commands = []
    for name, value in changes.items():
        name = canonical_help_layer(name)
        if name is None or name not in document.doc.layers:
            raise ValueError("El grupo no existe en el dibujo.")
        layer = document.doc.layers.get(name)
        if layer.is_frozen():
            raise ValueError("Descongela el grupo desde el gestor de capas.")
        if layer.is_on() != bool(value):
            commands.append(HelpLayerVisibilityCommand(value, name))
    if not commands:
        return False
    install_guide_snap_policy(document)
    ctx.execute(commands[0] if len(commands) == 1 else CompositeCommand(
        "Visibilidad de grupos de ayuda", commands))
    _clear_active_snap(ctx)
    panel = getattr(ctx.host, "_layers_panel", None)
    if panel is not None:
        panel.refresh()
    return True


def toggle_help_visibility(ctx, *args):
    document = ctx.document
    if document is None:
        ctx.echo(_t("Abre un dibujo primero."))
        return
    try:
        _check_modelspace(document)
        names = existing_help_layers(document)
        if not names:
            ctx.echo(_t("Todavía no hay capas de líneas de ayuda."))
            return
        available = [name for name in names if not document.doc.layers.get(name).is_frozen()]
        if not available:
            ctx.echo(_t("Las capas de ayuda están congeladas. Descongélalas en el gestor de capas."))
            return
        visible = not any(layer_visible(document, name) for name in available)
        set_group_visibility(ctx, {name: visible for name in available})
        ctx.echo(_t("Grupos de ayuda no congelados visibles.") if visible else
                 _t("Líneas de ayuda ocultas; sus referencias también están suspendidas."))
        if visible and not help_snap_enabled(document):
            ctx.echo(_t("Las referencias de ayuda siguen desactivadas manualmente."))
    except ValueError as exc:
        ctx.echo(_t(str(exc)))


def toggle_help_snap(ctx, *args):
    document = ctx.document
    if document is None:
        ctx.echo(_t("Abre un dibujo primero."))
        return
    try:
        _check_modelspace(document)
    except ValueError as exc:
        ctx.echo(_t(str(exc)))
        return
    install_guide_snap_policy(document)
    enabled = not help_snap_enabled(document)
    setattr(document, _ENABLED, enabled)
    _clear_active_snap(ctx)
    if enabled:
        ctx.echo(_t("Referencias de ayuda activadas.") if help_layer_visible(document) else
                 _t("Referencias de ayuda activadas; estarán disponibles al mostrar la capa."))
    else:
        ctx.echo(_t("Referencias de ayuda desactivadas. Las demás referencias no cambian."))
