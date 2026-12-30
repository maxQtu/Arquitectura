# SPDX-License-Identifier: GPL-3.0-or-later
"""IngeCAD 0.8 plugin hooks used by Arquitectura.

This module keeps integration on the public level-2 plugin contract instead of
patching MainWindow, Qt timers, or core Tool classes at runtime.
"""
from __future__ import annotations
from .textos import _t

from core.commands import Command

from . import helplines
from .locking import is_locked_by_architecture
from .visibility import is_hidden_by_architecture
from .plant_references import protected as is_plant_reference


def _is_live_model_entity(document, entity):
    """Reject stale pick/selection references left after native ERASE.

    ezdxf unlink_entity() can keep a DXF entity alive in the entity DB while
    dropping it from Model space.  Its handle is not sufficient to prove that
    it remains selectable; native selection caches can still hold the object.
    """
    if document is None or entity is None or not getattr(entity, "is_alive", False):
        return False
    try:
        drawing = document.doc
        handle = entity.dxf.get("handle")
        return (entity.doc is drawing
                and entity.dxf.get("owner") == _edit_space(document).block_record_handle
                and handle is not None
                and drawing.entitydb.get(handle) is entity)
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


def _edit_space(document):
    """The space being edited: a layout sheet or a block in BEDIT, not only
    the model (IngeCAD's ``Document.current_space``)."""
    current = getattr(document, "current_space", None)
    return current() if callable(current) else document.doc.modelspace()


def _is_architecture_text(entity):
    """A text made by ARCHTEXT and friends; any other text keeps IngeCAD's
    own editor on double-click."""
    from .annotations import APPID as TEXT_APPID
    return entity.has_xdata(TEXT_APPID)


def _has_attributes(entity):
    """A block with attributes: its double-click opens IngeCAD's attribute
    editor, as in classic CAD."""
    return bool(getattr(entity, "attribs", None))


def _legacy_wall_data(entity):
    """Avoid JSON/XDATA decoding for ordinary CAD and modern axis faces."""
    try:
        from .linework import _data, actions
        if not entity.has_xdata(actions.APPID):
            return None
        data = _data(entity)
    except (ValueError, KeyError, AttributeError, TypeError):
        return None
    if (not data or data.get("type") not in ("parallel_face", "curved_face")
            or not isinstance(data.get("wall_id"), str) or not data.get("wall_id")):
        return None
    return data


def _wall_identity(entity):
    data = _legacy_wall_data(entity)
    return data["wall_id"] if data else None


def _expand_logical_walls(document, entities):
    """Expand idle selection of legacy physical walls, not tool selections.

    Group candidates once for this selection only. A shared ID is still only
    a hint: the original geometric support checks in wallgrips decide which
    straight faces belong to the picked physical wall (including COPY).
    """
    result = [entity for entity in entities if _is_live_model_entity(document, entity)]
    selected = [(entity, data) for entity in result
                if (data := _legacy_wall_data(entity)) is not None]
    if not selected or document is None:
        return result
    straight_ids = {data["wall_id"] for _, data in selected
                    if data["type"] == "parallel_face"}
    curved_ids = {data["wall_id"] for _, data in selected
                  if data["type"] == "curved_face"}
    handles = {entity.dxf.get("handle") for entity in result
               if entity.dxf.get("handle") is not None}
    straight = {}
    curved = []
    try:
        space = document.doc.modelspace()
    except (AttributeError, KeyError, TypeError):
        return result
    for entity in space:
        data = _legacy_wall_data(entity)
        if data is None:
            continue
        wall_id = data["wall_id"]
        if (wall_id in straight_ids and data["type"] == "parallel_face"
                and entity.dxftype() == "LINE"):
            straight.setdefault(wall_id, []).append(entity)
        # Preserve the old curved-wall expansion, including matching IDs
        # shared by legacy straight and curved faces, in modelspace order.
        if wall_id in curved_ids:
            curved.append(entity)

    def append_face(entity):
        handle = entity.dxf.get("handle")
        if handle is not None and handle in handles:
            return
        if not _is_live_model_entity(document, entity):
            return
        if is_hidden_by_architecture(entity) or is_locked_by_architecture(entity):
            return
        result.append(entity)
        if handle is not None:
            handles.add(handle)

    try:
        from .wallgrips import logical_wall_faces
    except ImportError:
        logical_wall_faces = None
    if logical_wall_faces is not None:
        for entity, data in selected:
            if data["type"] == "parallel_face":
                for face in logical_wall_faces(entity, candidates=straight.get(data["wall_id"], ())):
                    append_face(face)
    for entity in curved:
        append_face(entity)
    return result


def _ctrl_pressed():
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        return bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ControlModifier)
    except Exception:
        return False


def _is_generic_user_block(document, entity):
    """True only for plain user blocks: not Arquitectura, xref or anonymous."""
    name = entity.dxf.get("name") or ""
    if not name or name.startswith("*") or name.upper().startswith(("ARQ_", "ARQCOMP_")):
        return False
    block = document.doc.blocks.get(name)
    if block is None:
        return False
    try:
        if block.is_xref or block.is_xref_overlay or block.is_anonymous:
            return False
    except AttributeError:
        pass
    def arch_xdata(obj):
        try:
            return any(appid.upper().startswith(("INGECAD_ARQ", "INGECAD_ARCH", "ARQ_"))
                       for appid in obj.xdata.data.keys())
        except AttributeError:
            return False
    return not (arch_xdata(entity) or arch_xdata(block.block_record))


def _ctrl_block_edit(ctx, entity):
    """Ctrl+double click on a generic user block opens native BEDIT."""
    document = ctx.document
    if entity.dxftype() != "INSERT" or not _ctrl_pressed():
        return False
    if not _is_live_model_entity(document, entity) or not _is_generic_user_block(document, entity):
        return False
    if getattr(document, "edit_block", None):
        return True
    ctx.run_command("BEDIT " + entity.dxf.name)
    ctx.echo(_t("Editando el bloque en el editor de bloques; BSAVE guarda y BCLOSE cierra."))
    return True


def on_double_click(ctx, entity) -> bool:
    """Repeat/edit Architecture objects through PluginSpec.on_double_click."""
    document = ctx.document
    if document is None or entity is None:
        return False
    if is_plant_reference(entity):return False
    # Pillars: double click copies, Ctrl+double click edits dimensions.
    if entity.dxftype() in ("LWPOLYLINE", "CIRCLE", "LINE", "HATCH", "WIPEOUT") and _is_live_model_entity(document, entity):
        from .pillars import pillar_data
        outline = entity if pillar_data(entity) else None
        if outline is None:
            from .pillarassoc import detail_data, _references
            if detail_data(entity):
                refs = _references(entity)
                candidate = document.doc.entitydb.get(refs[0]) if refs else None
                if candidate is not None and pillar_data(candidate):
                    outline = candidate
        if outline is not None:
            if is_locked_by_architecture(outline):
                return True
            ctrl = False
            try:
                from PySide6.QtCore import Qt
                from PySide6.QtWidgets import QApplication
                ctrl = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ControlModifier)
            except Exception:
                ctrl = False
            from .tools_pillars import edit_pillar_dialog, repeat_pillar
            try:
                return edit_pillar_dialog(ctx, document, outline) if ctrl else repeat_pillar(ctx, document, outline)
            except (ValueError, TypeError, AttributeError) as exc:
                ctx.echo(str(exc))
                return True
    from .managed_zones_ui import edit_zone
    if edit_zone(ctx,entity):return True
    from .tools_replacefile import handle_double_click as replace_xref
    if replace_xref(ctx, entity):
        return True
    from .tools_carpentry_schedule import handle_double_click as schedule_double_click
    if schedule_double_click(ctx, entity):
        return True
    # Old linked views remain ordinary DXF geometry in the 2D transition.
    from .room_summary_ui import handle_double_click as summary_double_click
    if summary_double_click(ctx, entity):
        return True
    from .room_table_ui import handle_double_click as surface_double_click
    if surface_double_click(ctx, entity):
        return True
    if entity.dxftype() in ("LINE", "MTEXT") and _is_live_model_entity(document,entity):
        from .tools_selected_roof import handle_double_click as edit_selected_roof
        if edit_selected_roof(ctx,document,entity):
            return True
        from .edit_roofs import handle_double_click as edit_roof
        if edit_roof(ctx,document,entity):
            return True
    from .slabs import APPID as SLAB_APPID
    if (entity.dxftype() in ("LWPOLYLINE", "POLYLINE") and _is_live_model_entity(document,entity)
            and entity.has_xdata(SLAB_APPID)):
        if not is_locked_by_architecture(entity):
            from .tools_slabs import edit_slab_dialog
            try:
                edit_slab_dialog(ctx,document,entity)
            except (ValueError,TypeError,ArithmeticError) as exc:
                ctx.echo(_t(str(exc)))
        return True
    # The outline of a linked text callout is also an edit target. Verify its
    # backlink so a copied/stale polyline can never open an unrelated text.
    if entity.dxftype() == "LWPOLYLINE":
        from .textcallout import text_from_frame
        callout_text = text_from_frame(document, entity)
        if callout_text is not None:
            ctx.host._arquitectura_edit_text = {"handle": callout_text.dxf.handle}
            ctx.start_tool("ARCHEDITTEXT")
            return True
    # Components must take priority over the older generic INSERT double-click
    # behaviour, which starts ARCHBLOCKCOPY instead of an editing session.
    if entity.dxftype() == "INSERT":
        from .intelligent_stairs import APPID as STAIR_APPID
        from .stair_plan import APPID as PLAN_STAIR_APPID
        from .spiral_stairs import APPID as SPIRAL_APPID, PLAN_APPID as SPIRAL_PLAN_APPID
        from .railings import APPID as RAILING_APPID, PREFIX as RAILING_PREFIX, railing_data
        from .ramprun import APPID as RAMP_APPID
        if _is_live_model_entity(document,entity):
            block=document.doc.blocks.get(entity.dxf.name)
            if entity.has_xdata(RAILING_APPID) or (block is not None and entity.dxf.name.startswith(RAILING_PREFIX)
                                                      and block.block_record.has_xdata(RAILING_APPID)):
                if not (is_locked_by_architecture(entity) or document.doc.layers.get(entity.dxf.layer).is_locked()):
                    from .annotations import unit_factor
                    from .railing_catalog import edit_railing_dialog
                    try:
                        railing=railing_data(entity,block,unit_factor(document))
                        if railing is not None:
                            edit_railing_dialog(ctx,document,entity,railing)
                    except (ValueError,TypeError,ArithmeticError,KeyError,IndexError) as exc:
                        ctx.echo(_t(str(exc)))
                return True
            if block is not None and any(block.block_record.has_xdata(appid) for appid in (STAIR_APPID,PLAN_STAIR_APPID,RAMP_APPID,SPIRAL_APPID,SPIRAL_PLAN_APPID)):
                layer=document.doc.layers.get(entity.dxf.layer)
                if not (is_locked_by_architecture(entity) or layer.is_locked()):
                    if any(block.block_record.has_xdata(a) for a in (SPIRAL_APPID, SPIRAL_PLAN_APPID)):
                        from .tools_spiral_stairs import edit_spiral_dialog as edit
                    else:
                        from .edit_flights import edit_flight_dialog as edit
                    try:
                        edit(ctx, document, entity)
                    except (ValueError,TypeError,ArithmeticError,KeyError,IndexError) as exc:
                        ctx.echo(_t(str(exc)))
                return True
        from .ceilings import APPID as CEILING_APPID, PREFIX as CEILING_PREFIX, ceiling_data
        if _is_live_model_entity(document,entity):
            block=document.doc.blocks.get(entity.dxf.name)
            if entity.has_xdata(CEILING_APPID) or (block is not None and entity.dxf.name.startswith(CEILING_PREFIX)
                                                      and block.block_record.has_xdata(CEILING_APPID)):
                if not (is_locked_by_architecture(entity) or document.doc.layers.get(entity.dxf.layer).is_locked()):
                    if _ctrl_pressed():
                        # Ctrl+doble clic: editar la polilínea del techo.
                        # El hook recibe PluginContext (host, sin
                        # services): el pendiente va en el host y la
                        # herramienta lo recoge con su ToolContext.
                        ctx.host._arquitectura_edit_ceiling = entity.dxf.handle
                        ctx.start_tool('ARCHCEILINGEDITPOLY')
                        ctx.echo(_t('Editando el contorno del falso techo: clica cerca de un vértice para moverlo, Anadir/Quitar para vértices nuevos o sobrantes, Intro termina y Esc cancela.'))
                    else:
                        from .annotations import unit_factor
                        from .ceiling_catalog import edit_ceiling
                        try:
                            ceiling=ceiling_data(entity,block,unit_factor(document))
                            if ceiling is not None:
                                edit_ceiling(ctx,entity,ceiling)
                        except (ValueError,TypeError,ArithmeticError,KeyError,IndexError) as exc:
                            ctx.echo(_t(str(exc)))
                return True
        from .components import edit_component, component_name
        if component_name(entity) is not None:
            return edit_component(ctx, entity)
    try:
        from core.i18n import tr
        from .carpentry_doubleclick import (
            _wall_repeat, _axis_wall_at_face, axis_opening_from_projection,
        )
        from .linework import is_line_opening

        opening = axis_opening_from_projection(document, entity)
        if opening is not None:
            # Double click copies the carpentry exactly; Ctrl+double click
            # edits the inserted one.
            ctrl = False
            try:
                from PySide6.QtCore import Qt
                from PySide6.QtWidgets import QApplication
                ctrl = bool(QApplication.keyboardModifiers()
                            & Qt.KeyboardModifier.ControlModifier)
            except Exception:
                ctrl = False
            if ctrl:
                from .axis_scene_dxf import read_scene
                from .tools_axis_openings import edit_intelligent_opening
                try:
                    wall = read_scene(document.doc).get(opening.wall_id)
                    edit_intelligent_opening(ctx, document, opening, wall)
                except (ValueError, KeyError) as exc:
                    ctx.echo(_t(str(exc)))
                return True
            if opening.catalog_command:
                ctx.host._arquitectura_repeat_opening = {
                    'command': opening.catalog_command,
                    'width': opening.width,
                    'hinge': opening.handing,
                    'sill_m': opening.sill_m,
                    'height_m': opening.height_m,
                    'shutter': opening.shutter,
                    'type_name': opening.type_name,
                }
                ctx.start_tool(opening.catalog_command)
                ctx.echo(tr('Copiando la carpintería: elige el muro de destino. Ctrl+doble clic para editar.'))
                return True
            return True

        if is_line_opening(entity):
            if _is_live_model_entity(document, entity) and not is_locked_by_architecture(entity):
                layer = document.doc.layers.get(entity.dxf.layer) if entity.dxf.layer in document.doc.layers else None
                if layer is None or not layer.is_locked():
                    ctx.host._arquitectura_edit_opening = entity
                    ctx.start_tool('ARCHOPENEDIT')
            return True

        axis_wall = _axis_wall_at_face(document, entity)
        if axis_wall is not None and _ctrl_pressed():
            # Ctrl+double click edits the wall itself (thickness, partition
            # height, layer...); plain double click keeps repeating it below.
            if not is_locked_by_architecture(entity):
                from .tools_axis_properties import edit_wall_properties
                try:
                    edit_wall_properties(ctx, axis_wall)
                except (ValueError, KeyError, AttributeError, TypeError) as exc:
                    ctx.echo(_t(str(exc)))
            return True
        if axis_wall is not None and axis_wall.height_m is not None:
            if not is_locked_by_architecture(entity):
                from .tools_axis_properties import edit_murete_height
                edit_murete_height(ctx, axis_wall)
            return True

        # Preserve the continuous drawing workflow for intelligent and
        # legacy wall faces, using the thickness of the selected wall.
        if axis_wall is not None:
            thickness = axis_wall.thickness
        else:
            legacy_wall = _wall_repeat(document, entity, None)
            thickness = legacy_wall[1] if legacy_wall is not None else None
        if thickness is not None:
            command = "ARCHCHAIN"
            ctx.host._arquitectura_repeat_wall = {
                "command": command,
                "thickness": thickness,
                "next_slab": False,
            }
            ctx.start_tool(command)
            ctx.echo(tr(
                "Muro continuo con el grosor del muro seleccionado: marca puntos sucesivos; Intro termina el trazado abierto. Ctrl+doble clic para editar sus propiedades."
            ))
            return True

        if entity.dxftype() in ("TEXT", "MTEXT") and _is_architecture_text(entity):
            handle = entity.dxf.get("handle")
            if handle is None:
                return False
            ctx.host._arquitectura_edit_text = {"handle": handle}
            ctx.start_tool("ARCHEDITTEXT")
            return True

        if _ctrl_block_edit(ctx, entity):
            return True

        if entity.dxftype() == "INSERT" and not _has_attributes(entity):
            handle = entity.dxf.get("handle")
            if handle is None:
                return False
            ctx.host._arquitectura_repeat_block = {"handle": handle}
            ctx.start_tool("ARCHBLOCKCOPY")
            ctx.echo(tr(
                "Copying the selected block; click successive destinations, Tab or Ctrl+click rotates 45 degrees, Esc finishes."
            ))
            return True
    except (ValueError, KeyError, AttributeError, TypeError):
        return False
    return False


def _live_in_edit_space(document, entity):
    """Block Editor selections belong to its definition, NOT Model space."""
    if document is None or entity is None or not getattr(entity, "is_alive", False):
        return False
    try:
        space = document.current_space()
        handle = entity.dxf.get("handle")
        return (entity.doc is document.doc
                and entity.dxf.get("owner") == space.block_record_handle
                and handle is not None
                and document.doc.entitydb.get(handle) is entity)
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


def _keep_editor_selection(ctx, selected):
    """Do not accidentally deselect everything while native BEDIT is active."""
    return [entity for entity in selected
            if _live_in_edit_space(ctx.document, entity)
            and not is_hidden_by_architecture(entity)
            and not is_locked_by_architecture(entity)
            and not is_plant_reference(entity)]


def _copyable_guide(document, entity, copying):
    """The only exception to the protected guide selection is native COPY."""
    if not copying or not helplines.is_help_entity(entity):
        return False
    from core.isolate import hidden_handles
    return (helplines.layer_visible(document, entity.dxf.layer)
            and not helplines._layer_locked(document, entity.dxf.layer)
            and not bool(entity.dxf.get("invisible", 0))
            and entity.dxf.handle not in hidden_handles(document))


def on_selection_changed(ctx) -> None:
    """Protect helper/hidden/locked objects, except guides during COPY.

    IngeCAD 0.8 calls this hook on selection changes, including while a
    native tool is active. The input filter below also checks Enter.
    """
    host = ctx.host
    if getattr(host, "_arquitectura_selection_hook_running", False):
        return
    selected = list(ctx.selection)
    if not selected:
        return
    tool = getattr(getattr(host, "tools", None), "tool", None)
    copying = str(getattr(tool, "name", "")).upper() == "COPY"
    if getattr(ctx.document, "edit_block", None):
        kept = _keep_editor_selection(ctx, selected)
    else:
        kept = [
            entity for entity in selected
            if _is_live_model_entity(ctx.document, entity)
            and (not helplines.is_help_layer(entity.dxf.get("layer", "0"))
                 or _copyable_guide(ctx.document, entity, copying))
            and not is_hidden_by_architecture(entity)
            and not is_locked_by_architecture(entity)
            and not is_plant_reference(entity)
        ]
        kept = _expand_logical_walls(ctx.document, kept)
    selected_handles = {entity.dxf.get("handle") for entity in selected}
    kept_handles = {entity.dxf.get("handle") for entity in kept}
    if kept_handles == selected_handles:
        return
    host._arquitectura_selection_hook_running = True
    try:
        ctx.select(kept)
    finally:
        host._arquitectura_selection_hook_running = False


def selection_input_filter(ctx, text, state):
    """Scrub protected objects before Enter accepts a Select Objects set.

    Recheck the selection at the API-2 Enter filter, including sets accepted
    without an intervening selection-change notification. COPY alone accepts
    visible, unlocked guide entities.
    """
    if not getattr(state, "selecting", False) or text != "":
        return None
    host = ctx.host
    if getattr(host, "_arquitectura_selection_hook_running", False):
        return None
    selected = list(ctx.selection)
    if not selected:
        return None
    copying = str(getattr(state, "tool", "")).upper() == "COPY"
    if getattr(ctx.document, "edit_block", None):
        kept = _keep_editor_selection(ctx, selected)
    else:
        kept = [
            entity for entity in selected
            if _is_live_model_entity(ctx.document, entity)
            and (not helplines.is_help_layer(entity.dxf.get("layer", "0"))
                 or _copyable_guide(ctx.document, entity, copying))
            and not is_hidden_by_architecture(entity)
            and not is_locked_by_architecture(entity)
            and not is_plant_reference(entity)
        ]
    if len(kept) == len(selected):
        return None
    host._arquitectura_selection_hook_running = True
    try:
        ctx.select(kept)
    finally:
        host._arquitectura_selection_hook_running = False
    return None


class _RemoveHostedCarpentry(Command):
    """Remove a deleted wall's hosted symbols/jambs in the native ERASE undo step.

    Only Model-space entities still present after the host's ERASE are touched.
    Unlink (rather than destroy) them so undo restores the same handles/XDATA.
    """

    name = "Remove carpentry hosted by erased wall"
    needs_regen = True
    touches_blocks = True

    def __init__(self, entities):
        self.entities = tuple(dict.fromkeys(entities))
        self.removed_handles = []
        self._applied = False

    def do(self, document):
        if self._applied:
            raise ValueError("Hosted carpentry removal was already applied.")
        space = document.doc.modelspace()
        owner = space.block_record_handle
        self.removed = []
        try:
            for entity in self.entities:
                if (not getattr(entity, "is_alive", False)
                        or entity.dxf.get("owner") != owner):
                    continue
                # Never silently remove objects from locked layers.
                layer = entity.dxf.get("layer", "0")
                if layer in document.doc.layers and document.doc.layers.get(layer).is_locked():
                    raise ValueError("The hosted carpentry is on a locked layer.")
                space.unlink_entity(entity)
                self.removed.append(entity)
        except Exception:
            for entity in reversed(self.removed):
                if entity.is_alive and entity.dxf.get("owner") is None:
                    space.add_entity(entity)
            self.removed = []
            raise
        self.removed_handles = [entity.dxf.handle for entity in self.removed]
        self._applied = True
        if self.removed:
            document.dirty = True

    def undo(self, document):
        if not self._applied:
            return
        space = document.doc.modelspace()
        for entity in self.removed:
            if entity.is_alive and entity.dxf.get("owner") is None:
                space.add_entity(entity)
        self.removed_handles = []
        self._applied = False
        if self.removed:
            document.dirty = True


def _corner_window_erase_heal(document, metadata, symbol_entities):
    """Restore both wall arms only after a corner-window symbol was erased.

    All four original wall faces are persisted as geometric records in the
    symbol itself, so this also works on reopened DXF drawings. If a wall was
    edited after insertion, fail closed instead of overwriting edited faces.
    """
    import math
    from .linework import _data, _copy_line, _NativeCommand
    from .geometry import point2
    space = document.doc.modelspace()
    owner = space.block_record_handle
    originals = metadata.get('original_faces') or ()
    if len(originals) != 4:
        return None
    current = []
    rebuilt = []
    candidates = tuple(space)
    for original in originals:
        wall_id, face_idx = original.get('wall_id'), original.get('face')
        start, end = original.get('start'), original.get('end')
        if not wall_id or face_idx not in (0, 1) or not start or not end:
            return None
        matches = []
        for entity in candidates:
            if entity.dxftype() != 'LINE':
                continue
            data = _data(entity) or {}
            if data.get('type') != 'parallel_face' or data.get('wall_id') != wall_id or data.get('face') != face_idx:
                continue
            a, b = point2(entity.dxf.start), point2(entity.dxf.end)
            # Only an exact residual face with one old distant endpoint can be
            # repaired. A changed or fragmented arm is intentionally untouched.
            tol = max(1e-7, math.dist(start, end) * 1e-8)
            if (math.dist(a, start) <= tol or math.dist(a, end) <= tol
                    or math.dist(b, start) <= tol or math.dist(b, end) <= tol):
                matches.append(entity)
        if len(matches) != 1 or matches[0] in current:
            return None
        current.append(matches[0])
        rebuilt.append(_copy_line(matches[0], start, end))
    survivors = [entity for entity in symbol_entities
                 if entity.is_alive and entity.dxf.get('owner') == owner]
    return _NativeCommand(document, 'Restore erased corner window',
                          tuple(current) + tuple(survivors), rebuilt,
                          ('wall', 'window'), faces=tuple(rebuilt),
                          check_surroundings=False)


class _EraseRepairCommand(Command):
    """Follow-up for a native erase, executed in the same undo record."""

    name = "Repair Architecture after erase"
    needs_regen = True
    touches_blocks = True

    def __init__(self, openings, wall_faces, hosted_carpentry=(), corner_windows=()):
        self.openings = tuple(openings)
        self.wall_faces = tuple(wall_faces)
        self.hosted_carpentry = tuple(hosted_carpentry)
        self.corner_windows = tuple(corner_windows)
        self.commands = []
        self.removed_handles = []
        self._applied = False

    @staticmethod
    def _removed_from(commands):
        """Notify the host selection/spatial cache of every removed DXF entity."""
        return list(dict.fromkeys(
            handle
            for command in commands
            for handle in (getattr(command, "removed_handles", ()) or ())
            if handle is not None
        ))

    def do(self, document):
        if self._applied:
            raise ValueError("Architecture erase repair is already applied.")
        done = []
        try:
            from .linework import _NativeCommand
            if self.hosted_carpentry:
                command = _RemoveHostedCarpentry(self.hosted_carpentry)
                command.do(document)
                done.append(command)
            for metadata, symbols in self.corner_windows:
                try:
                    command = _corner_window_erase_heal(document, metadata, symbols)
                    if command is not None:
                        command.do(document)
                        done.append(command)
                except (ValueError, KeyError, AttributeError, TypeError):
                    continue
            # Opening plans are captured before the native ERASE, while the
            # symbol still belongs to Model space.  After ERASE only the six
            # surviving wall/jamb entities have to be replaced by two healed
            # faces; the already-erased symbol is intentionally not touched.
            for kind, surviving, faces in self.openings:
                try:
                    command = _NativeCommand(
                        document, "Heal erased opening", surviving, faces,
                        ("wall", kind), faces=faces, check_surroundings=False,
                    )
                    command.do(document)
                except (ValueError, KeyError, AttributeError, TypeError):
                    continue
                done.append(command)

            if self.wall_faces:
                from .wallerase import (
                    PostEraseSingleFaceHeal,
                    capture_erased_wall_faces,
                    heal_walls_after_erase,
                    prepare_single_face_bridge_repairs,
                )
                snapshots = capture_erased_wall_faces(document, self.wall_faces)
                wall_heal = heal_walls_after_erase(document, self.wall_faces)
                if wall_heal is not None:
                    wall_heal.do(document)
                    done.append(wall_heal)
                bridge_repairs, _handled = prepare_single_face_bridge_repairs(
                    document, snapshots
                )
                for command in bridge_repairs:
                    command.do(document)
                    done.append(command)
                if snapshots:
                    command = PostEraseSingleFaceHeal(snapshots)
                    command.do(document)
                    done.append(command)
        except Exception:
            for command in reversed(done):
                try:
                    command.undo(document)
                except Exception:
                    pass
            raise
        self.commands = done
        self.removed_handles = self._removed_from(done)
        self._applied = True

    def undo(self, document):
        if not self._applied:
            return
        removed = []
        for command in reversed(self.commands):
            command.undo(document)
            removed.extend(getattr(command, "removed_handles", ()) or ())
        self.removed_handles = list(dict.fromkeys(handle for handle in removed if handle is not None))
        self._applied = False


class ArchitectureEraseReactor:
    """Official level-2 reactor replacing ERASE/Delete monkeypatches.

    It watches only Architecture opening symbols and tagged straight wall
    faces. A removed object is ignored when an object with the same persistent
    Architecture identity replaces it, which prevents normal Architecture edit
    commands from being mistaken for an erase.
    """

    def before(self, document):
        try:
            from .actions import APPID
            from .linework import _data, _surroundings, is_line_opening

            if document is None or APPID not in document.doc.appids:
                return None
            space = document.doc.modelspace()
            openings = []
            walls = []
            corners = {}
            tagged = [entity for entity in space if entity.has_xdata(APPID)]
            for entity in tagged:
                data = _data(entity) or {}
                if data.get('type') != 'corner_window' or not data.get('corner_id'):
                    continue
                group = corners.setdefault(data['corner_id'], [data, []])
                group[1].append(entity)
            # Snapshot physical wall groups and their hosted carpentry before
            # native ERASE unlinks the face geometry. A wall can have many
            # fragmented face lines around doors and other junctions.
            for entity in tagged:
                if is_line_opening(entity):
                    data = _data(entity) or {}
                    try:
                        info, old, faces = _surroundings(document, entity)
                    except ValueError:
                        try:
                            info, old, faces = _surroundings(
                                document, entity, allow_reopened_hints=True
                            )
                        except ValueError:
                            continue
                    openings.append((
                        data.get("opening_id"), entity, info["kind"],
                        tuple(target for target in old if target is not entity),
                        tuple(faces),
                    ))
                    continue
                if entity.dxftype() != "LINE":
                    continue
                data = _data(entity)
                if (data and data.get("type") == "parallel_face"
                        and data.get("wall_id")
                        and data.get("face") in (0, 1)):
                    walls.append(((data["wall_id"], data["face"]), entity))
            if not openings and not walls and not corners:
                return None
            from .wallgrips import _all_local_wall_records, _opening_entities
            hosted_walls = []
            if walls:
                for record in _all_local_wall_records(document,(entity for _,entity in walls)):
                    carpentry = tuple(_opening_entities(record))
                    if carpentry:
                        hosted_walls.append((tuple(record["entities"]), carpentry))
            return (space.block_record_handle, tuple(openings), tuple(walls),
                    tuple(hosted_walls), tuple((meta, tuple(symbols)) for meta, symbols in corners.values()))
        except (AttributeError, TypeError, ValueError):
            return None

    def react(self, document, state):
        if not state:
            return None
        try:
            from .linework import _data, is_line_opening
            from .actions import APPID

            owner, openings, walls, hosted_walls, corners = state
            space = document.doc.modelspace()
            if space.block_record_handle != owner:
                return None

            current_opening_ids = set()
            current_wall_keys = set()
            for entity in space:
                if not entity.has_xdata(APPID):
                    continue
                if is_line_opening(entity):
                    data = _data(entity) or {}
                    opening_id = data.get("opening_id")
                    if opening_id:
                        current_opening_ids.add(opening_id)
                    continue
                if entity.dxftype() != "LINE":
                    continue
                data = _data(entity)
                if (data and data.get("type") == "parallel_face"
                        and data.get("wall_id")
                        and data.get("face") in (0, 1)):
                    current_wall_keys.add((data["wall_id"], data["face"]))

            erased_openings = []
            for opening_id, entity, kind, surviving, faces in openings:
                if entity.dxf.get("owner") == owner:
                    continue
                if opening_id and opening_id in current_opening_ids:
                    continue
                # An Architecture edit/remove command replaces the surrounding
                # wall geometry itself. Native ERASE of only the symbol leaves
                # all six surrounding entities in place; react only to that
                # case so plugin-owned opening operations are never duplicated.
                if not all(target.dxf.get("owner") == owner for target in surviving):
                    continue
                erased_openings.append((kind, surviving, faces))

            erased_walls = []
            for key, entity in walls:
                if entity.dxf.get("owner") == owner:
                    continue
                # Architecture editing operations normally replace a face with
                # another carrying the same wall/face identity. Do not treat
                # those replacements as user erasures.
                if key in current_wall_keys:
                    continue
                erased_walls.append(entity)

            # Only a completely erased *physical* wall removes its doors and
            # windows. Ordinary architectural edits replace tagged faces, and
            # deleting an isolated segment must not remove remote openings.
            hosted_to_remove = []
            for faces, hosted in hosted_walls:
                if any(face.dxf.get("owner") == owner for face in faces):
                    continue
                # Editing/reconstructing a wall replaces its LINE objects but
                # preserves (wall_id, face). That is not a user deletion.
                original_keys = set()
                for face in faces:
                    data = _data(face) or {}
                    if data.get("wall_id") and data.get("face") in (0, 1):
                        original_keys.add((data["wall_id"], data["face"]))
                if original_keys & current_wall_keys:
                    continue
                hosted_to_remove.extend(hosted)

            erased_corners = []
            for metadata, symbols in corners:
                if any(entity.dxf.get('owner') != owner for entity in symbols):
                    erased_corners.append((metadata, symbols))
            if not erased_openings and not erased_walls and not hosted_to_remove and not erased_corners:
                return None
            return _EraseRepairCommand(erased_openings, erased_walls,
                                       hosted_to_remove, erased_corners)
        except (AttributeError, TypeError, ValueError):
            return None


ERASE_REACTOR = ArchitectureEraseReactor()
