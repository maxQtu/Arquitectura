# SPDX-License-Identifier: GPL-3.0-or-later
"""Use the native incremental drawing path for new Architecture annotations."""

from . import actions
from .areahatch import HatchEnclosedAreas
from .dimensions import AddArchitectureDimensionCommand, COLOR, LAYER
from .editing import AtomicCommand
from .polygonfill import AddSolidPolygon, FillExistingPolygon
from .textactions import AddArchitectureTextCommand
from .textcallout import AddTextCalloutCommand
from .textedit import EditTextContentCommand


def install_annotation_overlay(host):
    controller = getattr(host, "tools", None)
    if controller is None or getattr(controller, "_arq_annotation_overlay", False):
        return
    execute = getattr(controller, "_execute_command", None)
    added = getattr(controller, "_added_entities", None)
    if not callable(execute) or not callable(added):
        return

    manager = getattr(host, "plugins", None)
    if manager is None:
        return

    active = None

    def execute_command(command):
        nonlocal active
        if isinstance(command, AddArchitectureDimensionCommand):
            dimensions = (command,)
        elif (isinstance(command, AtomicCommand) and command.commands
              and all(isinstance(item,AddArchitectureDimensionCommand) for item in command.commands)):
            dimensions = command.commands
        else:
            dimensions = ()
        is_text = isinstance(command, (AddArchitectureTextCommand, AddTextCalloutCommand))
        is_hatch = isinstance(command, (HatchEnclosedAreas, AddSolidPolygon, FillExistingPolygon))
        is_callout_edit = isinstance(command, EditTextContentCommand) and command.is_callout
        document = getattr(host, "document", None)
        if (document is None or not manager.is_active("arquitectura")
                or document.active_layout is not None or document.edit_block is not None
                or not (dimensions or is_text or is_hatch or is_callout_edit)):
            return execute(command)

        name = LAYER if dimensions else actions.LAYERS["label"][0]
        if (dimensions or is_text) and name in document.doc.layers:
            layer = document.doc.layers.get(name)
            # If inserting would restyle the whole layer, the native overlay
            # alone cannot redraw the existing entities.
            if (layer.dxf.lineweight != actions.LAYER_LINEWEIGHTS[name]
                    or (dimensions and (abs(layer.dxf.color) != COLOR
                                          or layer.dxf.hasattr("true_color")))):
                return execute(command)

        previous, active = active, None if is_callout_edit else (command,dimensions)
        had_instance_flag = "needs_regen" in vars(command)
        original_flag = command.needs_regen
        regen_timer = getattr(controller, "_regen_timer", None)
        merge_timer = getattr(controller, "_merge_timer", None)
        defer = dimensions and regen_timer is not None and merge_timer is not None and not regen_timer.isActive()
        try:
            command.needs_regen = False
            result = execute(command)
            if defer and regen_timer.isActive():
                # Our dimension already has its *D graphics. Use the same
                # quiet interval as the native overlay's other additions.
                regen_timer.stop()
                merge_timer.start()
            return result
        finally:
            if had_instance_flag:
                command.needs_regen = original_flag
            else:
                del command.needs_regen
            active = previous

    def added_entities(command):
        if active is not None and command is active[0]:
            if active[1]:
                return [item.entity for item in active[1] if item.entity is not None]
            if isinstance(command,AddArchitectureTextCommand):
                return [command.entity] if command.entity is not None else []
            if isinstance(command,AddSolidPolygon):
                return [command.hatch,command.outline]
            return list(command.entities)
        return added(command)

    controller._execute_command = execute_command
    controller._added_entities = added_entities
    controller._arq_annotation_overlay = True
