# SPDX-License-Identifier: GPL-3.0-or-later
"""Keep placed drawings out of the native wall-edit target selection."""


def reference_background(entity):
    from core.xrefs import is_xref_insert
    from .plant_references import protected

    return is_xref_insert(entity) or protected(entity)


def editable_target(document, entity):
    from .roomdetect import _visible

    if entity is None or not _visible(document.doc, entity) or reference_background(entity):
        return False
    name = entity.dxf.get("layer", "0")
    layers = document.doc.layers
    hidden = getattr(document, "_isolated_hidden", None) or ()
    return (name not in layers or not layers.get(name).is_locked()) and entity.dxf.handle not in hidden


def install_native_edit_selection(host):
    controller = getattr(host, "tools", None)
    plugins = getattr(host, "plugins", None)
    if controller is None or plugins is None or getattr(controller, "_arq_native_edit_selection", False):
        return
    if not all(callable(getattr(controller, name, None)) for name in (
        "_shown", "pick_cycling", "reset_pick_cycle", "edges_geometry",
    )):
        return

    from tools.edit import ExtendTool, FilletTool, TrimTool
    from tools.lengthen import LengthenTool
    from .axis_native_optin import native_bridge_active

    edge_tools = (TrimTool, ExtendTool)
    edit_tools = (*edge_tools, FilletTool, LengthenTool)
    original_shown = controller._shown
    original_pick = controller.pick_cycling
    original_edges = controller.edges_geometry
    implicit_edges = False

    def active():
        return (isinstance(controller.tool, edit_tools) and plugins.is_active("arquitectura")
                and native_bridge_active())

    def picking_targets():
        return controller._selecting_for is not controller.tool

    def shown(handles):
        handles = original_shown(handles)
        document = controller.document
        if not handles or document is None or not active():
            return handles
        entities = (document.doc.entitydb.get(handle) for handle in handles)
        if not implicit_edges and picking_targets():
            return [entity.dxf.handle for entity in entities if editable_target(document, entity)]
        return [entity.dxf.handle for entity in entities
                if entity is not None and entity.is_alive and not entity.dxf.get("invisible", 0)
                and (not implicit_edges or not reference_background(entity))]

    def pick(point):
        # Native selection cycling can reuse a previous tool's cached picks.
        cycle = controller._cycle
        if cycle is not None and active() and shown(cycle[1]) != cycle[1]:
            controller.reset_pick_cycle()
        return original_pick(point)

    def edges(handles=None, exclude=None, near=None):
        nonlocal implicit_edges
        if handles is not None or not isinstance(controller.tool, edge_tools) or not active():
            return original_edges(handles, exclude=exclude, near=near)
        previous = implicit_edges
        implicit_edges = True
        try:
            return original_edges(None, exclude=exclude, near=near)
        finally:
            implicit_edges = previous

    controller._shown = shown
    controller.pick_cycling = pick
    controller.edges_geometry = edges
    controller._arq_native_edit_selection = True
