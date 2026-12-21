# SPDX-License-Identifier: GPL-3.0-or-later
"""Reversible bridge for native MOVE/ERASE/COPY/MIRROR and axis-first walls.

Activation is deferred to the plugin document/selection lifecycle, never
during module import. ARCHSMARTEDITOFF prevents automatic reactivation for
the rest of this plugin session; ARCHSMARTEDITON explicitly re-enables it.
"""
from __future__ import annotations
from .textos import _t

import sys

from tools import edit as native_edit
from tools import modify as native_modify
from tools import lengthen as native_lengthen
from core import actions as native_actions
from .tools_axis_native import _move_command, _move_targets, _edit_command, _copy_command, _mirror_command, _stretch_command, _opening_stretch_preview, _rotate_command, _scale_command, _array_command, _split_selection
from .tools import _document
from .actividad import plugin_is_active

_ORIGINAL_MOVE = native_edit.MoveTool._apply
_ORIGINAL_MOVE_SELECTION = native_edit.MoveTool.on_selection
_ORIGINAL_MOVE_PREVIEW = native_edit.MoveTool.preview_segments
_ORIGINAL_MOVE_POINT = native_edit.MoveTool.on_point
_ORIGINAL_ERASE = native_edit.EraseTool.on_selection
_ORIGINAL_COPY = native_edit.CopyTool._apply
_ORIGINAL_COPY_SELECTION = native_edit.CopyTool.on_selection
_ORIGINAL_COPY_POINT = native_edit.CopyTool.on_point
_ORIGINAL_MIRROR_OPTION = native_edit.MirrorTool.on_option
_ORIGINAL_MIRROR_SELECTION = native_edit.MirrorTool.on_selection
_ORIGINAL_STRETCH_COMMIT = native_modify.StretchTool._commit
_ORIGINAL_STRETCH_PREVIEW = native_modify.StretchTool.preview_segments
_ORIGINAL_ROTATE = native_edit.RotateTool._rotate
_ORIGINAL_ROTATE_POINT = native_edit.RotateTool.on_point
_ORIGINAL_ROTATE_SELECTION = native_edit.RotateTool.on_selection
_ORIGINAL_OFFSET_EMIT = native_edit.OffsetTool._emit
_ORIGINAL_SCALE = native_edit.ScaleTool._scale
_ORIGINAL_SCALE_SELECTION = native_edit.ScaleTool.on_selection
_ORIGINAL_SCALE_POINT = native_edit.ScaleTool.on_point
_ORIGINAL_ARRAY_PLACE = native_modify.ArrayTool._place
_ORIGINAL_ARRAY_POLAR = native_modify.ArrayTool._take_rotate
_ORIGINAL_TRIM_APPLY = native_edit.TrimTool.apply_to_entity
_ORIGINAL_EXTEND_APPLY = native_edit.ExtendTool.apply_to_entity
_ORIGINAL_EXTEND_TARGETS = native_edit.ExtendTool.on_target_entities
_ORIGINAL_EXTEND_FENCE_PASS = native_edit.ExtendTool._fence_pass
_ORIGINAL_BREAK_POINT = native_modify.BreakTool.on_point
_ORIGINAL_JOIN_SELECTION = native_modify.JoinTool.on_selection
_ORIGINAL_PROPERTY_DO = native_actions.SetPropertyCommand.do
_ORIGINAL_PROPERTY_UNDO = native_actions.SetPropertyCommand.undo
_ORIGINAL_MATCH_START = native_modify.MatchPropTool.start
_ORIGINAL_MATCH_SOURCE = native_modify.MatchPropTool._take_source
_ORIGINAL_FILLET_POINT = native_edit.FilletTool.on_point
_ORIGINAL_CHAMFER_POINT = native_modify.ChamferTool.on_point
_ORIGINAL_LENGTHEN_POINT = native_lengthen.LengthenTool.on_point
_ORIGINAL_LENGTHEN_REPORT = native_lengthen.LengthenTool._report
_ORIGINAL_MATCH_TARGETS = native_modify.MatchPropTool.on_target_entities
_ACTIVE = False
_AUTO_DISABLED = False
_ORIGINAL_DELETE_SELECTION = None
_DELETE_CONTROLLER = None


def _native_move_on_selection(self, entities):
    """Native MOVE selects/previews all projected parts of JOIN-linked axes.

    This keeps ghost geometry consistent with the atomic multi-wall MOVE.
    Ordinary DXF entities remain in the selected set unchanged.
    """
    if not plugin_is_active():
        return _ORIGINAL_MOVE_SELECTION(self, entities)
    from .axis_scene_dxf import is_axis_projection, projection_wall_id, selected_axis_ids, read_scene
    if entities and any(is_axis_projection(e) for e in entities):
        try:
            document = _document(self.ctx)
            scene = read_scene(document.doc)
            ids, openings, ordinary = _move_targets(document, entities)
            chosen = set(scene.connected_component(ids))
            if chosen or openings:
                projected = [e for e in document.doc.modelspace().query('LINE')
                             if projection_wall_id(e) in chosen]
                from .axis_scene_dxf import projection_opening_id
                selected_openings = set(openings)
                projected.extend(e for e in document.doc.modelspace().query('LINE')
                                 if projection_wall_id(e) not in chosen
                                 and projection_opening_id(e) in selected_openings)
                if projected:
                    entities = projected + ordinary
        except (ValueError, KeyError, AttributeError):
            pass
    return _ORIGINAL_MOVE_SELECTION(self, entities)


def _native_move_point(self, point):
    if not plugin_is_active():
        return _ORIGINAL_MOVE_POINT(self, point)
    was_base = getattr(self, '_base', None)
    result = _ORIGINAL_MOVE_POINT(self, point)
    if was_base is None and getattr(self, '_base', None) is not None:
        try:
            ids, openings, ordinary = _move_targets(_document(self.ctx), self._entities)
            if openings and not ids:
                self.ghost_entities = ordinary
        except (ValueError, KeyError, AttributeError):
            pass
    return result


def _native_move_preview(self, cursor):
    if not plugin_is_active():
        return _ORIGINAL_MOVE_PREVIEW(self, cursor)
    segments = _ORIGINAL_MOVE_PREVIEW(self, cursor)
    base = getattr(self, '_base', None)
    if base is None:
        return segments
    try:
        document = _document(self.ctx)
        ids, openings, ordinary = _move_targets(document, self._entities)
        if openings and not ids:
            from .axis_scene_dxf import projection_opening_id
            selected = [e for e in self._entities if projection_opening_id(e)]
            segments.extend(_opening_stretch_preview(document, selected,
                ((-1e18,-1e18,1e18,1e18),), cursor[0]-base[0], cursor[1]-base[1], 1e-6))
    except (ValueError, KeyError, AttributeError):
        pass
    return segments


def _native_move(self, dx, dy, last):
    if not plugin_is_active():
        return _ORIGINAL_MOVE(self, dx, dy, last)
    entities = getattr(self, '_entities', [])
    if not entities:
        return _ORIGINAL_MOVE(self, dx, dy, last)
    from .axis_scene_dxf import is_axis_projection
    if not any(is_axis_projection(e) for e in entities):
        return _ORIGINAL_MOVE(self, dx, dy, last)
    try:
        command = _move_command(_document(self.ctx), entities, dx, dy)
        if command is not None:
            self.ctx.execute(command)
    except (ValueError, KeyError) as exc:
        self.ctx.echo(_t('MOVE: muro inteligente no modificado: ') + _t(str(exc)))
    self.ctx.finish()


def _native_erase(self, entities):
    if not plugin_is_active():
        return _ORIGINAL_ERASE(self, entities)
    if not entities:
        return _ORIGINAL_ERASE(self, entities)
    from .axis_scene_dxf import is_axis_projection
    if not any(is_axis_projection(e) for e in entities):
        return _ORIGINAL_ERASE(self, entities)
    try:
        command = _edit_command(_document(self.ctx), entities, delete=True)
        if command is not None:
            self.ctx.execute(command)
    except (ValueError, KeyError) as exc:
        self.ctx.echo(_t('ERASE: muro inteligente no modificado: ') + _t(str(exc)))
    self.ctx.finish()



def _native_copy_on_selection(self, entities):
    """Show a complete connected wall component in the native COPY ghost.

    The immutable selection identities are cached by _copy_source before the
    first placement regenerates modelspace LINEs. Normal CAD stays untouched.
    """
    if not plugin_is_active():
        return _ORIGINAL_COPY_SELECTION(self, entities)
    from .axis_scene_dxf import (is_axis_projection, projection_wall_id,
                                 selected_axis_ids, read_scene)
    if entities and any(is_axis_projection(e) for e in entities):
        try:
            document = _document(self.ctx)
            scene = read_scene(document.doc)
            ids = set(scene.connected_component(selected_axis_ids(scene, entities)))
            projected = [e for e in document.doc.modelspace().query('LINE')
                         if projection_wall_id(e) in ids]
            if projected:
                entities = projected + [e for e in entities if not is_axis_projection(e)]
        except (ValueError, KeyError, AttributeError):
            pass
    self._axis_copy_source = None  # new native selection, not a prior placement
    return _ORIGINAL_COPY_SELECTION(self, entities)


def _copy_source(self):
    """Keep immutable wall identities across multiple COPY placements.

    The first copy replaces projected LINEs; the original DXF entities in the
    native tool's selection are then dead and must never be classified again.
    """
    source = getattr(self, '_axis_copy_source', None)
    if source is not None:
        return source
    entities = getattr(self, '_entities', [])
    from .axis_scene_dxf import is_axis_projection
    if not any(is_axis_projection(e) for e in entities):
        return None
    document = _document(self.ctx)
    source = _split_selection(document, entities)
    self._axis_copy_source = source
    return source


def _native_copy(self, dx, dy, last):
    if not plugin_is_active():
        return _ORIGINAL_COPY(self, dx, dy, last)
    entities = getattr(self, '_entities', [])
    if not entities:
        return _ORIGINAL_COPY(self, dx, dy, last)
    try:
        source = _copy_source(self)
        if source is None:
            return _ORIGINAL_COPY(self, dx, dy, last)
        command = _copy_command(_document(self.ctx), entities, dx, dy,
                                cached_selection=source)
        if command is None:
            return self.ctx.finish()
        self.ctx.execute(command)
    except (ValueError, KeyError) as exc:
        self.ctx.echo(_t('COPY: muro inteligente no copiado: ') + _t(str(exc)))
        self.ctx.finish()
        return
    self._copies += 1
    if last:
        self.ctx.finish()
    else:
        self._ask_more()


def _native_copy_point(self, point):
    """Respect native COPY Array/Fit while duplicating logical axes."""
    if not plugin_is_active():
        return _ORIGINAL_COPY_POINT(self, point)
    if getattr(self, '_array', None) != 'point':
        return _ORIGINAL_COPY_POINT(self, point)
    entities = getattr(self, '_entities', [])
    try:
        source = _copy_source(self)
        if source is None:
            return _ORIGINAL_COPY_POINT(self, point)
        from core.commands import CompositeCommand
        gaps = self._items - 1
        if gaps < 1:
            self.ctx.echo(_t('COPY: numero de elementos no valido'))
            return
        dx, dy = point[0] - self._base[0], point[1] - self._base[1]
        if self._fit:
            dx, dy = dx / gaps, dy / gaps
        doc = _document(self.ctx)
        commands = [_copy_command(doc, entities, dx*k, dy*k,
                                  cached_selection=source)
                    for k in range(1, gaps + 1)]
        self.ctx.execute(CompositeCommand('COPY', [cmd for cmd in commands if cmd is not None]))
    except (ValueError, KeyError) as exc:
        self.ctx.echo(_t('COPY: muros no copiados: ') + _t(str(exc)))
        self.ctx.finish()
        return
    self._copies += 1
    self._array = None
    self._fit = False
    self._ask_more()


def _native_mirror_on_selection(self, entities):
    """A selected face represents its full tangent component in MIRROR.

    Use the original native selection lifecycle and preserve normal CAD items.
    """
    if not plugin_is_active():
        return _ORIGINAL_MIRROR_SELECTION(self, entities)
    from .axis_scene_dxf import (is_axis_projection, projection_wall_id,
                                 selected_axis_ids, read_scene)
    if entities and any(is_axis_projection(e) for e in entities):
        try:
            document = _document(self.ctx)
            scene = read_scene(document.doc)
            ids = set(scene.connected_component(selected_axis_ids(scene, entities)))
            projected = [e for e in document.doc.modelspace().query('LINE')
                         if projection_wall_id(e) in ids]
            if projected:
                entities = projected + [e for e in entities if not is_axis_projection(e)]
        except (ValueError, KeyError, AttributeError):
            pass
    return _ORIGINAL_MIRROR_SELECTION(self, entities)


def _native_mirror_option(self, text):
    """Preserve MIRROR prompts and Yes/No semantics; mirror axes, not faces."""
    if not plugin_is_active():
        return _ORIGINAL_MIRROR_OPTION(self, text)
    if getattr(self, '_p2', None) is None:
        return _ORIGINAL_MIRROR_OPTION(self, text)
    entities = getattr(self, '_entities', [])
    from .axis_scene_dxf import is_axis_projection
    if not any(is_axis_projection(e) for e in entities):
        return _ORIGINAL_MIRROR_OPTION(self, text)
    token = self.option(text) or text.upper()
    if token in ('Y', 'YES', 'S', 'SI'):
        keep_source = False
    elif token in ('N', 'NO', ''):
        keep_source = True
    else:
        return False
    try:
        command = _mirror_command(_document(self.ctx), entities, self._p1,
                                  self._p2, keep_source=keep_source)
        if command is not None:
            self.ctx.execute(command)
    except (ValueError, KeyError) as exc:
        self.ctx.echo(_t('MIRROR: muro inteligente no reflejado: ') + _t(str(exc)))
    self.ctx.finish()
    return True


def _native_rotate_on_selection(self, entities):
    """Expand a picked wall face to all of its rendered pieces for ROTATE.

    Native ROTATE otherwise keeps just the picked LINE as its active object;
    its ghost shows one arc chord or a single face while caps stay put.
    The expansion is scoped to this one tool, not the editor's selection.
    """
    if not plugin_is_active():
        return _ORIGINAL_ROTATE_SELECTION(self, entities)
    from .axis_scene_dxf import (is_axis_projection, projection_wall_id,
                                 read_scene, selected_axis_ids)
    if entities and any(is_axis_projection(e) for e in entities):
        try:
            doc = _document(self.ctx).doc
            scene = read_scene(doc)
            selected = set(scene.connected_component(selected_axis_ids(scene, entities)))
            found = [e for e in doc.modelspace().query('LINE')
                     if projection_wall_id(e) in selected]
            if found:
                ordinary = [e for e in entities if not is_axis_projection(e)]
                entities = found + ordinary
        except (ValueError, KeyError, AttributeError):
            pass  # Never prevent selection if the document is malformed.
    return _ORIGINAL_ROTATE_SELECTION(self, entities)


def _native_rotate_on_point(self, point):
    """Show all faces and caps of selected walls during native ROTATE.

    IngeCAD's RotateTool sets ``ghost_entities`` to the *picked LINEs* when
    the rotation base point is chosen. A wall is one logical object backed
    by many projection LINEs, so this otherwise previews only one face (or
    a tiny piece of a curved wall), leaving the other faces/caps stationary.
    This is preview-only: never enlarge ``_entities`` or modify the DXF.
    """
    if not plugin_is_active():
        return _ORIGINAL_ROTATE_POINT(self, point)
    was_asking_base = getattr(self, '_base', None) is None
    result = _ORIGINAL_ROTATE_POINT(self, point)
    if not was_asking_base or getattr(self, '_base', None) is None:
        return result
    entities = getattr(self, '_entities', ())
    from .axis_scene_dxf import (is_axis_projection, projection_wall_id,
                                 read_scene, selected_axis_ids)
    if not any(is_axis_projection(e) for e in entities):
        return result
    try:
        doc = _document(self.ctx).doc
        scene = read_scene(doc)
        selected = set(scene.connected_component(selected_axis_ids(scene, entities)))
        # Reuse the actual selected projection objects where possible, and
        # extend the preview with every LINE belonging to their wall IDs.
        generated = [e for e in doc.modelspace().query('LINE')
                     if projection_wall_id(e) in selected]
        ordinary = [e for e in entities if not is_axis_projection(e)]
        if generated:
            self.ghost_entities = generated + ordinary
    except (KeyError, ValueError, AttributeError):
        # Leave the native ghost alone on malformed or stale drawings.
        pass
    return result


def _native_rotate(self, angle):
    """Rotate the wall axes; keep native ROTATE prompts and Reference/Copy."""
    if not plugin_is_active():
        return _ORIGINAL_ROTATE(self, angle)
    entities = getattr(self, '_entities', ())
    from .axis_scene_dxf import is_axis_projection
    if not any(is_axis_projection(e) for e in entities):
        return _ORIGINAL_ROTATE(self, angle)
    try:
        command = _rotate_command(_document(self.ctx), entities,
                                  self._base, angle, copy=self._copy)
        if command is not None:
            self.ctx.execute(command)
            # Last-angle persistence mirrors the native tool's convention.
            type(self).angle = angle % 360.0
    except (ValueError, KeyError) as exc:
        self.ctx.echo(_t('ROTATE: muro inteligente no modificado: ') + _t(str(exc)))
    self.ctx.finish()



def _native_scale_on_selection(self, entities):
    """Expand a picked wall face to every JOIN-linked axis and its projection.

    Unlike a raw DXF SCALE the native ghost must show the whole architectural
    component, not just the selected face or a single arc chord.
    """
    if not plugin_is_active():
        return _ORIGINAL_SCALE_SELECTION(self, entities)
    from .axis_scene_dxf import (is_axis_projection, projection_wall_id,
                                 read_scene, selected_axis_ids)
    if entities and any(is_axis_projection(e) for e in entities):
        try:
            doc = _document(self.ctx).doc
            scene = read_scene(doc)
            ids = set(scene.connected_component(selected_axis_ids(scene, entities)))
            projection = [e for e in doc.modelspace().query('LINE')
                          if projection_wall_id(e) in ids]
            if projection:
                entities = projection + [e for e in entities if not is_axis_projection(e)]
        except (ValueError, KeyError, AttributeError):
            pass
    return _ORIGINAL_SCALE_SELECTION(self, entities)


def _native_scale_point(self, point):
    """Preview every generated face/cap, not only the picked chord."""
    if not plugin_is_active():
        return _ORIGINAL_SCALE_POINT(self, point)
    before = getattr(self, '_base', None)
    result = _ORIGINAL_SCALE_POINT(self, point)
    if before is not None or getattr(self, '_base', None) is None:
        return result
    from .axis_scene_dxf import (is_axis_projection, projection_wall_id,
                                 read_scene, selected_axis_ids)
    selected_entities = getattr(self, '_entities', ())
    if not any(is_axis_projection(e) for e in selected_entities):
        return result
    try:
        doc = _document(self.ctx).doc
        scene = read_scene(doc)
        ids = set(scene.connected_component(selected_axis_ids(scene, selected_entities)))
        generated = [e for e in doc.modelspace().query('LINE')
                     if projection_wall_id(e) in ids]
        ordinary = [e for e in selected_entities if not is_axis_projection(e)]
        if generated:
            self.ghost_entities = generated + ordinary
    except (ValueError, KeyError, AttributeError):
        pass
    return result


def _native_scale(self, factor):
    """Scale the wall axis/radius/thickness, preserving native prompts."""
    if not plugin_is_active():
        return _ORIGINAL_SCALE(self, factor)
    entities = getattr(self, '_entities', ())
    from .axis_scene_dxf import is_axis_projection
    if not any(is_axis_projection(e) for e in entities):
        return _ORIGINAL_SCALE(self, factor)
    if not isinstance(factor, (int, float)) or not __import__('math').isfinite(factor) or factor <= 0:
        return _ORIGINAL_SCALE(self, factor)
    try:
        command = _scale_command(_document(self.ctx), entities,
                                 self._base, factor, copy=self._copy)
        if command is not None:
            self.ctx.execute(command)
    except (ValueError, KeyError) as exc:
        self.ctx.echo(_t('SCALE: muro inteligente no escalado: ') + _t(str(exc)))
    self.ctx.finish()


def _native_array_place(self, col_spacing):
    """Keep native -ARRAY rectangular prompts, but copy authoritative axes."""
    if not plugin_is_active():
        return _ORIGINAL_ARRAY_PLACE(self, col_spacing)
    from .axis_scene_dxf import is_axis_projection
    entities = getattr(self, '_entities', ())
    if not any(is_axis_projection(e) for e in entities):
        return _ORIGINAL_ARRAY_PLACE(self, col_spacing)
    try:
        command = _array_command(_document(self.ctx), entities, rows=self._rows,
            cols=self._cols, row_spacing=self._row_spacing,
            col_spacing=col_spacing, ucs_angle=self.ucs().angle)
        if command is not None:
            self.ctx.execute(command)
        self.ctx.echo(_t('ARRAY: matriz de muros inteligentes creada.'))
    except (ValueError, KeyError) as exc:
        self.ctx.echo(_t('ARRAY: no se pudo crear la matriz: ')+_t(str(exc)))
    self.ctx.finish()
    return True


def _native_array_polar(self, text):
    """Keep native -ARRAY polar Yes/No choice and circular axes."""
    if not plugin_is_active():
        return _ORIGINAL_ARRAY_POLAR(self, text)
    from .axis_scene_dxf import is_axis_projection
    entities = getattr(self, '_entities', ())
    if not any(is_axis_projection(e) for e in entities):
        return _ORIGINAL_ARRAY_POLAR(self, text)
    rotate = not (self.option(text) or text.strip().upper()).startswith('N')
    try:
        command = _array_command(_document(self.ctx), entities,
            center=self._center, count=self._count, fill=self._fill, rotate=rotate)
        if command is not None:
            self.ctx.execute(command)
        self.ctx.echo(_t('ARRAY: matriz polar de muros inteligentes creada.'))
    except (ValueError, KeyError) as exc:
        self.ctx.echo(_t('ARRAY: no se pudo crear la matriz: ')+_t(str(exc)))
    self.ctx.finish()
    return True


def _native_offset_emit(self, entity, side):
    """Keep native OFFSET prompts; create an axis wall instead of a LINE.

    Through is computed from the authoritative wall centreline, and Erase
    Source belongs to the same undo step. Ordinary DXF uses native OFFSET.
    """
    if not plugin_is_active():
        return _ORIGINAL_OFFSET_EMIT(self, entity, side)
    from .axis_scene_dxf import is_axis_projection, projection_wall_id, read_scene, selected_axis_ids
    if not is_axis_projection(entity):
        return _ORIGINAL_OFFSET_EMIT(self, entity, side)
    try:
        document = _document(self.ctx)
        scene = read_scene(document.doc)
        ids = selected_axis_ids(scene, [entity])
        if len(ids) != 1:
            raise ValueError('No se puede identificar un unico muro')
        from .axis_offset import AxisWallOffsetChange
        offset_layer = None
        if type(self).layer_mode == 'current':
            offset_layer = document.doc.header.get('$CLAYER', '0')
        command = AxisWallOffsetChange(
            document, ids[0], side,
            None if self._through else type(self).distance,
            erase_source=type(self).erase_source, layer=offset_layer)
        self.ctx.execute(command)
        self._done_any = True
    except (ValueError, KeyError) as exc:
        self.ctx.echo(_t('OFFSET: muro inteligente no desfasado: ') + _t(str(exc)))


def _native_stretch_commit(self, dx, dy):
    """Use native crossing selection and prompt; edit logical axes, not faces."""
    if not plugin_is_active():
        return _ORIGINAL_STRETCH_COMMIT(self, dx, dy)
    entities = getattr(self, '_entities', [])
    from .axis_scene_dxf import is_axis_projection
    if not any(is_axis_projection(e) for e in entities):
        return _ORIGINAL_STRETCH_COMMIT(self, dx, dy)
    try:
        command = _stretch_command(_document(self.ctx), entities,
                                   getattr(self, '_rects', ()), dx, dy)
        if command is not None:
            self.ctx.execute(command)
    except (ValueError, KeyError) as exc:
        self.ctx.echo(_t('STRETCH: elemento inteligente no modificado: ') + _t(str(exc)))
    self.ctx.finish()


def _native_stretch_preview(self, cursor):
    """Show a real opening-and-jamb ghost while dragging with STRETCH."""
    if not plugin_is_active():
        return _ORIGINAL_STRETCH_PREVIEW(self, cursor)
    from .axis_scene_dxf import is_axis_projection, projection_opening_id
    from .tools_axis_native import _whole_selection
    entities = getattr(self, '_entities', ())
    rects = getattr(self, '_rects', ())
    if not any(projection_opening_id(e) for e in entities):
        if not _whole_selection(rects) or not any(is_axis_projection(e) for e in entities):
            return _ORIGINAL_STRETCH_PREVIEW(self, cursor)
    base = getattr(self, '_base', None)
    if base is None:
        return []
    dx, dy = cursor[0]-base[0], cursor[1]-base[1]
    segments = [(base, cursor)]
    if dx or dy:
        try:
            segments.extend(_opening_stretch_preview(
                _document(self.ctx), entities, getattr(self, '_rects', ()),
                dx, dy, self._tolerance()))
        except (ValueError, KeyError, AttributeError):
            pass
    return segments


def _native_delete_selection(self):
    """Delete-key path: same wall-aware edit as ERASE, not raw DXF erasure."""
    if self.tool is not None:
        return False
    entities = self._selection_entities()
    if not entities:
        return False
    from .axis_scene_dxf import is_axis_projection
    if not any(is_axis_projection(e) for e in entities):
        return _ORIGINAL_DELETE_SELECTION(self)
    try:
        command = _edit_command(self.window.document, entities, delete=True)
        if command is not None:
            self._execute(command)
    except (ValueError, KeyError) as exc:
        self.window.command_line.echo(_t('Supr: muro inteligente no modificado: ') + _t(str(exc)))
        return False
    self.clear_selection()
    return True


_ORIGINAL_CTRL_X_COPY = None


def _native_copy_selection(self, cut=False, base=None):
    """Ctrl+X: copy as IngeCAD does, then cut walls through the scene.

    The host cuts with a raw EraseCommand: the wall stayed in the scene and
    came back with the next wall command (a cut house reappeared whole).
    """
    original = _ORIGINAL_CTRL_X_COPY
    if not cut or not plugin_is_active():
        return original(self, cut=cut, base=base)
    entities = self._selection_entities()
    from .axis_scene_dxf import is_axis_projection
    if not any(is_axis_projection(e) for e in entities):
        return original(self, cut=cut, base=base)
    if not original(self, cut=False, base=base):
        return False
    try:
        command = _edit_command(self.window.document, entities, delete=True)
        if command is not None:
            self._execute(command)
    except (ValueError, KeyError) as exc:
        self.window.command_line.echo(_t('Cortar: muro inteligente copiado pero no borrado: ') + _t(str(exc)))
        return True
    self.clear_selection()
    return True


def _enable_delete_key_bridge():
    """Patch only the already-loaded GUI controller, never import Qt at startup."""
    global _ORIGINAL_DELETE_SELECTION, _DELETE_CONTROLLER
    module = sys.modules.get('views.tool_controller')
    cls = getattr(module, 'ToolController', None) if module else None
    if cls is None:
        return False
    current = cls.delete_selection
    if current is _native_delete_selection:
        return True
    if _DELETE_CONTROLLER is not None and cls is not _DELETE_CONTROLLER:
        return False
    if _ORIGINAL_DELETE_SELECTION is not None and current is not _ORIGINAL_DELETE_SELECTION:
        return False
    if _ORIGINAL_DELETE_SELECTION is None:
        _ORIGINAL_DELETE_SELECTION = current
    _DELETE_CONTROLLER = cls
    cls.delete_selection = _native_delete_selection
    global _ORIGINAL_CTRL_X_COPY
    if cls.copy_selection is not _native_copy_selection:
        _ORIGINAL_CTRL_X_COPY = cls.copy_selection
        cls.copy_selection = _native_copy_selection
    return True


def _disable_delete_key_bridge():
    if (_DELETE_CONTROLLER is not None and _ORIGINAL_DELETE_SELECTION is not None
            and _DELETE_CONTROLLER.delete_selection is _native_delete_selection):
        _DELETE_CONTROLLER.delete_selection = _ORIGINAL_DELETE_SELECTION
    if (_DELETE_CONTROLLER is not None and _ORIGINAL_CTRL_X_COPY is not None
            and _DELETE_CONTROLLER.copy_selection is _native_copy_selection):
        _DELETE_CONTROLLER.copy_selection = _ORIGINAL_CTRL_X_COPY

def _open_document(ctx):
    """The open drawing, or None: then the bridges leave the tool to IngeCAD."""
    try:
        return _document(ctx)
    except ValueError:
        return None


def _native_trim_apply(self, entity, point):
    """Respect native cutting edge selection and Undo, but change the axis."""
    if not plugin_is_active():
        return _ORIGINAL_TRIM_APPLY(self, entity, point)
    if _open_document(self.ctx) is None:
        return _ORIGINAL_TRIM_APPLY(self, entity, point)
    from .axis_scene_dxf import is_axis_projection
    from .native_edit_selection import editable_target
    if not editable_target(_document(self.ctx), entity):
        return
    if not is_axis_projection(entity):
        return _ORIGINAL_TRIM_APPLY(self,entity,point)
    if getattr(self,'shift',False) and getattr(self,'trim_mode',True):
        return _native_extend_apply(self,entity,point)
    try:
        from .axis_trim import prepare_native_trim
        from .axis_commands import AxisWallTrimChange
        doc=_document(self.ctx)
        wall_id,segments,caps=prepare_native_trim(doc.doc,entity,point,
                                           getattr(self,'_edges_handles',None),include_caps=True)
        cmd=AxisWallTrimChange(doc,wall_id,segments,cap_skews=caps)
        edges=None if getattr(self,'_edges_handles',None) is None else list(self._edges_handles)
        self.ctx.execute(cmd)
        grouping=getattr(self,'_grouping',None)
        if grouping is not None:
            grouping[1]+=1
        else:
            self._history.append([edges,1])
    except (ValueError,KeyError,AttributeError) as exc:
        self.ctx.echo(_t('TRIM: muro no recortado: ')+_t(str(exc)))


def _extend_cutter_snapshot(self, doc):
    """Freeze boundary *identity*, not transient DXF projection handles.

    Each axis edit regenerates every visible contour.  The handles chosen as
    boundary edges at the start of EXTEND disappear after the first edit.
    Carry the logical wall IDs and normal CAD segments through the command.
    """
    from .axis_trim import _entity_cutters
    handles = getattr(self, '_edges_handles', None)
    if handles is None:
        # Quick mode: all current logical walls and ordinary CAD lines act
        # as boundaries.  The scene will provide all logical walls itself.
        return None, None
    signature = tuple(handles)
    cached = getattr(self, '_axis_extend_cutters', None)
    if cached is None or cached[0] != signature:
        ids, lines = _entity_cutters(doc.doc, handles, '')
        cached = (signature, frozenset(ids), tuple(lines))
        self._axis_extend_cutters = cached
    return cached[1], cached[2]


def _extend_wall_by_id(self, wall_id, point):
    """Extend one authoritative wall using the *current* scene."""
    from .axis_extend import extend_axis
    from .axis_scene_dxf import read_scene
    from .axis_commands import AxisWallExtendChange
    from .axis_walls import AxisWall,CurvedAxisWall
    doc = _document(self.ctx)
    scene = read_scene(doc.doc)
    wall = scene.get(wall_id)
    if not isinstance(wall,(AxisWall,CurvedAxisWall)):
        raise ValueError('Tipo de muro no soportado')
    selected, ordinary = _extend_cutter_snapshot(self, doc)
    if ordinary is None:
        # Use current ordinary geometry in Quick mode (never stale handles).
        from .axis_trim import _entity_cutters
        _ids, ordinary = _entity_cutters(doc.doc, None, wall_id)
    start, end = extend_axis(scene, wall, point, ordinary,
                             selected_wall_ids=selected)
    cmd = AxisWallExtendChange(doc, wall_id, start, end,
                               curved=isinstance(wall,CurvedAxisWall))
    edges = None if getattr(self, '_edges_handles', None) is None \
        else list(self._edges_handles)
    self.ctx.execute(cmd)
    grouping = getattr(self, '_grouping', None)
    if grouping is not None:
        grouping[1] += 1
    else:
        self._history.append([edges, 1])


def _native_extend_apply(self, entity, point):
    """Repeat EXTEND on logical wall IDs despite regenerated DXF faces."""
    if not plugin_is_active():
        return _ORIGINAL_EXTEND_APPLY(self, entity, point)
    if _open_document(self.ctx) is None:
        return _ORIGINAL_EXTEND_APPLY(self, entity, point)
    from .axis_scene_dxf import is_axis_projection, projection_wall_id, selected_axis_ids, read_scene
    from .native_edit_selection import editable_target
    if not editable_target(_document(self.ctx), entity):
        return
    if not is_axis_projection(entity):
        return _ORIGINAL_EXTEND_APPLY(self, entity, point)
    if getattr(self, 'shift', False) and not getattr(self, 'trim_mode', False):
        return _native_trim_apply(self, entity, point)
    try:
        scene = read_scene(_document(self.ctx).doc)
        wall_id = projection_wall_id(entity)
        if wall_id is None:
            ids = selected_axis_ids(scene, [entity])
            if len(ids) != 1:
                raise ValueError('No se identifica un unico muro')
            wall_id = ids[0]
        _extend_wall_by_id(self, wall_id, point)
    except (ValueError, KeyError, AttributeError) as exc:
        self.ctx.echo(_t('EXTEND: muro no alargado: ') + _t(str(exc)))


def _native_extend_targets(self, entities, rect):
    """Multi-target crossing: snapshot targets before any contour rebuild.

    IngeCAD passes an entity list obtained from the pre-edit spatial index;
    after the first write_scene() all those projected LINE objects are dead.
    The wall identifiers must be captured before the first modification.
    """
    if not plugin_is_active():
        return _ORIGINAL_EXTEND_TARGETS(self, entities, rect)
    from .axis_scene_dxf import is_axis_projection, projection_wall_id, selected_axis_ids, read_scene
    from .axis_walls import AxisWall
    from .native_edit_selection import editable_target
    if getattr(self, 'shift', False):
        return _ORIGINAL_EXTEND_TARGETS(self, entities, rect)
    cx, cy = (rect[0]+rect[2])/2, (rect[1]+rect[3])/2
    center = (cx, cy)
    doc = _document(self.ctx)
    scene = read_scene(doc.doc)
    pending, normal, seen = [], [], set()
    for entity in entities:
        if not editable_target(doc, entity):
            continue
        if not is_axis_projection(entity):
            normal.append(entity)
            continue
        try:
            wall_id = projection_wall_id(entity)
            if wall_id is None:
                ids = selected_axis_ids(scene, [entity])
                wall_id = ids[0] if len(ids) == 1 else None
            if wall_id is None or wall_id in seen:
                continue
            if not isinstance(scene.get(wall_id), AxisWall):
                continue
            # Host uses the nearest point on each selected entity.  For
            # axis walls, the rectangular center picks the intended end.
            pending.append((wall_id, center))
            seen.add(wall_id)
        except (ValueError, KeyError) as exc:
            self.ctx.echo(_t('EXTEND: muro omitido: ') + _t(str(exc)))
    # Ordinary CAD entities are handled natively; do them before rebuilding
    # the intelligent contours, so their original entity objects stay alive.
    if normal:
        _ORIGINAL_EXTEND_TARGETS(self, normal, rect)
    for wall_id, point in pending:
        try:
            _extend_wall_by_id(self, wall_id, point)
        except (ValueError, KeyError, AttributeError) as exc:
            self.ctx.echo(_t('EXTEND: muro no alargado: ') + _t(str(exc)))
    if pending:
        self._object_prompt()


def _native_extend_fence_pass(self, index, fence, done):
    """Fence follows the same ID-first principle as crossing selection."""
    if not plugin_is_active():
        return _ORIGINAL_EXTEND_FENCE_PASS(self, index, fence, done)
    from .axis_scene_dxf import is_axis_projection, projection_wall_id, selected_axis_ids, read_scene
    from .axis_walls import AxisWall
    from .native_edit_selection import editable_target
    from tools.edit import _fence_crossing
    if getattr(self, 'shift', False):
        return _ORIGINAL_EXTEND_FENCE_PASS(self, index, fence, done)
    doc = _document(self.ctx)
    scene = read_scene(doc.doc)
    normal, pending, wall_seen = [], [], set()
    for a, b in zip(fence, fence[1:]):
        rect=(min(a[0],b[0]),min(a[1],b[1]),max(a[0],b[0]),max(a[1],b[1]))
        for handle in index.crossing(rect):
            entity=index.entity(handle)
            if handle in done or not editable_target(doc, entity):
                continue
            point=_fence_crossing(entity,a,b)
            if point is None:
                continue
            done.add(handle)
            if not is_axis_projection(entity):
                normal.append((entity,point))
                continue
            try:
                wid=projection_wall_id(entity)
                if wid is None:
                    ids=selected_axis_ids(scene,[entity])
                    wid=ids[0] if len(ids)==1 else None
                if wid and wid not in wall_seen and isinstance(scene.get(wid),AxisWall):
                    wall_seen.add(wid)
                    pending.append((wid,point))
            except (ValueError,KeyError) as exc:
                self.ctx.echo(_t('EXTEND: muro omitido: ')+_t(str(exc)))
    for entity,point in normal:
        if entity.is_alive:
            _ORIGINAL_EXTEND_APPLY(self,entity,point)
    for wall_id,point in pending:
        try:
            _extend_wall_by_id(self,wall_id,point)
        except (ValueError,KeyError,AttributeError) as exc:
            self.ctx.echo(_t('EXTEND: muro no alargado: ')+_t(str(exc)))


def _native_break_on_point(self, point):
    """Break a straight or circular wall axis; ordinary CAD is unchanged."""
    if not plugin_is_active():
        return _ORIGINAL_BREAK_POINT(self, point)
    if getattr(self, '_entity', None) is None or getattr(self, '_await_first', False):
        return _ORIGINAL_BREAK_POINT(self, point)
    from .axis_scene_dxf import is_axis_projection
    entity=self._entity
    if not is_axis_projection(entity):
        return _ORIGINAL_BREAK_POINT(self,point)
    from .axis_break import prepare_native_break
    from .axis_commands import AxisWallBreakChange
    try:
        document=_document(self.ctx)
        wall_id,segments=prepare_native_break(document.doc,entity,self._first,point)
        self.ctx.execute(AxisWallBreakChange(document,wall_id,segments))
    except (ValueError,KeyError,AttributeError) as exc:
        self.ctx.echo(_t('BREAK: muro no partido: ')+_t(str(exc)))
    self.ctx.finish()


def _native_join_on_selection(self, entities):
    """JOIN complete walls; ordinary CAD selections retain the host behavior."""
    if not plugin_is_active():
        return _ORIGINAL_JOIN_SELECTION(self, entities)
    if not entities:
        return _ORIGINAL_JOIN_SELECTION(self,entities)
    from .axis_scene_dxf import is_axis_projection
    if not any(is_axis_projection(e) for e in entities):
        return _ORIGINAL_JOIN_SELECTION(self,entities)
    try:
        if not all(is_axis_projection(e) for e in entities):
            raise ValueError('No mezcles muros inteligentes y lineas CAD normales en JOIN')
        from .axis_join import prepare_native_join
        from .axis_commands import AxisWallJoinChange
        document=_document(self.ctx)
        ids,joined=prepare_native_join(document.doc,entities)
        self.ctx.execute(AxisWallJoinChange(document,ids))
        if joined is None:
            self.ctx.echo(_t('JOIN: conexion tangencial registrada; los ejes recto y curvo siguen siendo independientes.'))
        else:
            self.ctx.echo(_t('JOIN: ')+str(len(ids))+_t(' muros unidos en un solo eje inteligente.'))
    except (ValueError,KeyError,AttributeError) as exc:
        self.ctx.echo(_t('JOIN: no se han unido los muros: ')+_t(str(exc)))
    self.ctx.finish()




def _sync_axis_property(document, ids, prop, values):
    """Synchronize authoritative wall data and *all* projected faces in-place.

    A native layer/property action may hold DXF entity references for its
    subsequent undo operations.  Do NOT call write_scene here: it would
    destroy those entities and invalidate the native CompositeCommand.
    """
    from dataclasses import replace
    from .axis_scene_dxf import read_scene, projection_wall_id, _RECORD
    scene = read_scene(document.doc)
    if not ids:
        return
    field = {'layer':'layer', 'color':'color', 'linetype':'linetype',
             'lineweight':'lineweight'}[prop]
    for wall_id in ids:
        if wall_id not in values:
            continue
        scene._walls[wall_id] = replace(scene.get(wall_id), **{field: values[wall_id]})
    record = document.doc.rootdict[_RECORD]
    payload = scene.to_json()
    record.reset([(1, payload[i:i+250]) for i in range(0,len(payload),250)])
    for entity in document.doc.modelspace().query('LINE'):
        owner = projection_wall_id(entity)
        if owner in values:
            entity.dxf.set(prop, values[owner])
    document.dirty = True


def _native_property_do(self, document):
    """Keep a native Properties-bar edit and the wall axes in one undo step."""
    if not plugin_is_active():
        return _ORIGINAL_PROPERTY_DO(self, document)
    from .axis_scene_dxf import read_scene, is_axis_projection, selected_axis_ids
    if self.prop not in ('layer', 'color', 'linetype', 'lineweight'):
        return _ORIGINAL_PROPERTY_DO(self, document)
    projections = [e for e in self.entities if is_axis_projection(e)]
    if not projections:
        return _ORIGINAL_PROPERTY_DO(self, document)
    scene = read_scene(document.doc)
    ids = selected_axis_ids(scene, projections)
    # Linked axes must remain graphically compatible after an edit.
    affected = tuple(scene.connected_component(ids))
    self._axis_property_before = {key:getattr(scene.get(key), self.prop)
                                  for key in affected}
    self._axis_property_ids = affected
    _ORIGINAL_PROPERTY_DO(self, document)
    try:
        _sync_axis_property(document, affected, self.prop,
                            {key:self.value for key in affected})
    except Exception:
        _ORIGINAL_PROPERTY_UNDO(self, document)
        raise


def _native_property_undo(self, document):
    if not plugin_is_active():
        return _ORIGINAL_PROPERTY_UNDO(self, document)
    old = getattr(self, '_axis_property_before', None)
    _ORIGINAL_PROPERTY_UNDO(self, document)
    if old:
        _sync_axis_property(document, tuple(old), self.prop, old)

def _native_match_start(self):
    """Require an explicit source when an intelligent wall was preselected.

    IngeCAD's native MATCHPROP silently uses the sole pickfirst entity as
    source.  A selected wall face (or one logical wall expanded to several
    DXF faces) must not become the source without a fresh user click: the
    resulting source/destination inversion changes the wrong wall's layer.
    Ordinary CAD keeps its original pickfirst MATCHPROP behaviour.
    """
    if not plugin_is_active():
        return _ORIGINAL_MATCH_START(self)
    from .axis_scene_dxf import is_axis_projection
    services = getattr(self.ctx, 'services', None)
    selected_fn = getattr(services, 'selected_entities', None)
    chosen = list(selected_fn()) if callable(selected_fn) else []
    if not any(is_axis_projection(entity) for entity in chosen):
        return _ORIGINAL_MATCH_START(self)
    clear = getattr(services, 'clear_selection', None)
    if callable(clear):
        clear()
    self.name = 'MATCHPROP'
    self._source = None
    self._axis_match_source = None
    self.accepts_target_windows = False
    self.prompt('Select source object:')


def _native_match_take_source(self, entity):
    """Cache logical properties because any target repaint invalidates DXF LINEs."""
    if not plugin_is_active():
        return _ORIGINAL_MATCH_SOURCE(self, entity)
    from .axis_scene_dxf import is_axis_projection, selected_axis_ids, read_scene
    self._axis_match_source = None
    self._axis_match_graphics = (256, 'BYLAYER', -1)
    if is_axis_projection(entity):
        try:
            doc = _document(self.ctx).doc
            ids = selected_axis_ids(read_scene(doc), [entity])
            if len(ids) != 1:
                raise ValueError('Origen de muro ambiguo')
            wall = read_scene(doc).get(ids[0])
            self._axis_match_source = (wall.wall_id, wall.thickness, wall.layer)
            self._axis_match_graphics = (wall.color, wall.linetype, wall.lineweight)
        except (ValueError, KeyError, AttributeError) as exc:
            self.ctx.echo(_t('MATCHPROP: origen inteligente no valido: ') + _t(str(exc)))
            return
    return _ORIGINAL_MATCH_SOURCE(self, entity)


def _native_match_targets(self, entities, rect):
    """Apply architectural props per batch, retaining native multi-pick workflow."""
    if not plugin_is_active():
        return _ORIGINAL_MATCH_TARGETS(self, entities, rect)
    from .axis_scene_dxf import is_axis_projection, selected_axis_ids, read_scene
    source = getattr(self, '_axis_match_source', None)
    if source is None:
        # A normal CAD source must never silently update authoritative axes.
        ordinary = [e for e in entities if not is_axis_projection(e)]
        return _ORIGINAL_MATCH_TARGETS(self, ordinary, rect)
    doc = _document(self.ctx)
    projected = [e for e in entities if is_axis_projection(e)]
    ordinary = [e for e in entities if not is_axis_projection(e)]
    if not projected and not ordinary:
        return
    try:
        ids = selected_axis_ids(read_scene(doc.doc), projected) if projected else ()
        ids = tuple(key for key in ids if key != source[0])
        if ids:
            from .axis_commands import AxisWallMatchPropChange
            self.ctx.execute(AxisWallMatchPropChange(doc, source[1], source[2], ids, source_id=source[0],
                                                     color=getattr(self, '_axis_match_graphics', (256, 'BYLAYER', -1))[0],
                                                     linetype=getattr(self, '_axis_match_graphics', (256, 'BYLAYER', -1))[1],
                                                     lineweight=getattr(self, '_axis_match_graphics', (256, 'BYLAYER', -1))[2]))
        if ordinary:
            # Normal CAD targets receive DXF properties from the clicked face;
            # cache this as a snapshot because repaint destroyed the source LINE.
            self.ctx.echo(_t('MATCHPROP: entidades CAD normales no modificadas desde origen inteligente; use origen CAD para propiedades DXF.'))
    except (ValueError, KeyError, AttributeError) as exc:
        self.ctx.echo(_t('MATCHPROP: no se igualaron los muros: ') + _t(str(exc)))
    # Do not finish: MATCHPROP must accept more destinations until Enter.



def _native_lengthen_report(self, entity):
    """Report the authoritative axis length, not a rendered face chord."""
    if not plugin_is_active():
        return _ORIGINAL_LENGTHEN_REPORT(self, entity)
    from .axis_scene_dxf import is_axis_projection, selected_axis_ids, read_scene
    if not is_axis_projection(entity):
        return _ORIGINAL_LENGTHEN_REPORT(self, entity)
    import math
    from .axis_walls import CurvedAxisWall
    try:
        scene = read_scene(_document(self.ctx).doc)
        ids = selected_axis_ids(scene, [entity])
        if len(ids) != 1:
            raise ValueError('Seleccion de muro ambigua')
        wall = scene.get(ids[0])
        length = math.radians(wall.sweep)*wall.radius if isinstance(wall, CurvedAxisWall) else math.dist(wall.start,wall.end)
        if isinstance(wall, CurvedAxisWall):
            self.ctx.echo(_t('Longitud de eje: {:.4f}, angulo incluido: {:.2f}').format(length, wall.sweep))
        else:
            self.ctx.echo(_t('Longitud de eje: {:.4f}').format(length))
    except (ValueError, KeyError, AttributeError) as exc:
        self.ctx.echo(_t('LENGTHEN: longitud no disponible: ')+_t(str(exc)))


def _native_lengthen_point(self, point):
    """Keep native LENGTHEN prompts, looping, option parsing and Undo.

    The DXF contour LINE is disposable, so all calculations use the wall ID
    and authoritative centreline. DY picks are cached across redraws.
    """
    if not plugin_is_active():
        return _ORIGINAL_LENGTHEN_POINT(self, point)
    from .axis_scene_dxf import is_axis_projection, selected_axis_ids, read_scene
    import math
    from .axis_walls import AxisWall, CurvedAxisWall
    from .axis_commands import AxisWallLengthenChange
    from .axis_lengthen import lengthen_axis
    if getattr(self, '_await', None) is not None:
        return _ORIGINAL_LENGTHEN_POINT(self, point)
    dynamic_id = getattr(self, '_axis_lengthen_dynamic_id', None)
    if dynamic_id is not None:
        self._axis_lengthen_dynamic_id = None
        self._dynamic_entity = None
        self._dynamic_pick = None
        self.entity_picker = True
        try:
            doc = _document(self.ctx)
            wall = read_scene(doc.doc).get(dynamic_id)
            start, end, curved = lengthen_axis(wall, self._axis_lengthen_dynamic_pick, 'DY', 0, new_end=point)
            self._run(AxisWallLengthenChange(doc, dynamic_id, start, end, curved=curved))
        except (ValueError, KeyError, AttributeError) as exc:
            self.ctx.echo(_t('LENGTHEN: muro no modificado: ')+_t(str(exc)))
        self.prompt('Select an object to change or [Undo]:')
        return
    services = self.ctx.services
    if services is None:
        return _ORIGINAL_LENGTHEN_POINT(self, point)
    entity = services.pick_entity(point)
    if entity is None or not is_axis_projection(entity):
        # Hand IngeCAD's LENGTHEN the object already picked. Letting it pick
        # again advanced IngeCAD's selection cycle, so on overlapping objects
        # it took the one *under* the object clicked.
        services.pick_entity = lambda _point: entity
        try:
            return _ORIGINAL_LENGTHEN_POINT(self, point)
        finally:
            del services.pick_entity
    if getattr(self, '_mode', None) is None:
        self._report(entity)
        self.prompt('Select an object or [DElta/Percent/Total/DYnamic]:')
        return
    try:
        doc = _document(self.ctx)
        ids = selected_axis_ids(read_scene(doc.doc), [entity])
        if len(ids) != 1:
            raise ValueError('Seleccion de muro ambigua')
        wid = ids[0]
        wall = read_scene(doc.doc).get(wid)
        if self._mode == 'DY':
            self._axis_lengthen_dynamic_id = wid
            self._axis_lengthen_dynamic_pick = tuple(point[:2])
            self.entity_picker = False
            self.prompt('Specify new end point:')
            return
        start, end, curved = lengthen_axis(wall, point, self._mode, self._value)
        self._run(AxisWallLengthenChange(doc, wid, start, end, curved=curved))
    except (ValueError, KeyError, AttributeError) as exc:
        self.ctx.echo(_t('LENGTHEN: muro no modificado: ')+_t(str(exc)))
    self.prompt('Select an object to change or [Undo]:')


def _native_fillet_on_point(self, point):
    """Honor native FILLET options/picks; change axes, never projected LINEs."""
    if not plugin_is_active():
        return _ORIGINAL_FILLET_POINT(self, point)
    first=getattr(self,'_first',None)
    if getattr(self,'_await',None)=='polyline' or first is None:
        return _ORIGINAL_FILLET_POINT(self,point)
    entity=self.ctx.services.pick_entity(point)
    from .axis_scene_dxf import projection_wall_id
    id1=projection_wall_id(first)
    id2=projection_wall_id(entity) if entity is not None else None
    if id1 is None and id2 is None:
        return _ORIGINAL_FILLET_POINT(self,point)
    try:
        if not id1 or not id2:
            raise ValueError('No se pueden mezclar muros inteligentes y entidades CAD')
        if id1==id2:
            raise ValueError('Selecciona dos muros diferentes')
        # Reject incompatible intelligent walls *before* invoking the native
        # command/history. In particular a wall in layer 0 must not inherit
        # ARQ-MUROS merely because it was the first projection picked.
        from .axis_scene_dxf import read_scene
        scene=read_scene(_document(self.ctx).doc)
        left,right=scene.get(id1),scene.get(id2)
        radius=0.0 if getattr(self,'shift',False) else type(self).radius
        if left.layer != right.layer:
            raise ValueError('FILLET necesita muros de la misma capa')
        if radius > 0 and abs(left.thickness-right.thickness)>scene.tolerance:
            raise ValueError('FILLET con radio positivo necesita muros de igual espesor')
        from core import trimmode
        from .axis_commands import AxisWallFilletChange
        command=AxisWallFilletChange(_document(self.ctx),id1,self._first_pick,
                                     id2,point,radius,trim=trimmode.trimmode())
        self.ctx.execute(command)
        self._after_fillet()
    except (ValueError,KeyError,AttributeError) as exc:
        self.ctx.echo(_t('FILLET: muros no modificados: ')+_t(str(exc)))
        if getattr(self,'_multiple',False):
            self._first_prompt()
        else:
            self.ctx.finish()


def _native_chamfer_on_point(self,point):
    """Keep native CHAMFER options, but replace whole wall axes, not faces."""
    if not plugin_is_active():
        return _ORIGINAL_CHAMFER_POINT(self,point)
    if getattr(self,'_await',None)=='polyline':
        return _ORIGINAL_CHAMFER_POINT(self,point)
    services=getattr(self.ctx,'services',None)
    entity=services.pick_entity(point) if services else None
    from .axis_scene_dxf import projection_wall_id,read_scene
    first=getattr(self,'_first',None)
    if first is None:
        return _ORIGINAL_CHAMFER_POINT(self,point)
    id1=projection_wall_id(first)
    id2=projection_wall_id(entity) if entity is not None else None
    if id1 is None and id2 is None:
        return _ORIGINAL_CHAMFER_POINT(self,point)
    try:
        if not id1 or not id2:
            raise ValueError('No se pueden mezclar muros inteligentes y entidades CAD')
        if id1==id2:
            raise ValueError('Selecciona dos muros diferentes')
        # Reject incompatible intelligent walls *before* invoking the native
        # command/history. In particular a wall in layer 0 must not inherit
        # ARQ-MUROS merely because it was the first projection picked.
        from .axis_scene_dxf import read_scene
        scene=read_scene(_document(self.ctx).doc)
        left,right=scene.get(id1),scene.get(id2)
        if (left.layer!=right.layer or
                abs(left.thickness-right.thickness)>scene.tolerance):
            raise ValueError('CHAMFER necesita muros de igual espesor y capa')
        from core import trimmode
        from .axis_commands import AxisWallChamferChange
        doc=_document(self.ctx)
        if getattr(self,'shift',False):
            d1,d2=0.0,0.0
        elif type(self).method=='A':
            from .axis_chamfer import chamfer_distances
            scene=read_scene(doc.doc)
            d1,d2=chamfer_distances(scene.get(id1),self._first_pick,
                                     scene.get(id2),point,type(self).length,type(self).angle)
        else:
            d1,d2=type(self).dist1,type(self).dist2
        command=AxisWallChamferChange(doc,id1,self._first_pick,id2,point,
                                      d1,d2,trim=trimmode.trimmode())
        self.ctx.execute(command)
        self._after()
    except (ValueError,KeyError,AttributeError) as exc:
        self.ctx.echo(_t('CHAMFER: muros no modificados: ')+_t(str(exc)))
        if getattr(self,'_multiple',False):
            self._first_prompt()
        else:
            self.ctx.finish()


def native_bridge_active():
    return (_ACTIVE and native_edit.MoveTool._apply is _native_move
            and native_edit.MoveTool.on_selection is _native_move_on_selection
            and native_edit.MoveTool.preview_segments is _native_move_preview
            and native_edit.MoveTool.on_point is _native_move_point
            and native_edit.EraseTool.on_selection is _native_erase
            and native_edit.CopyTool._apply is _native_copy
            and native_edit.CopyTool.on_selection is _native_copy_on_selection
            and native_edit.CopyTool.on_point is _native_copy_point
            and native_edit.MirrorTool.on_option is _native_mirror_option
            and native_edit.MirrorTool.on_selection is _native_mirror_on_selection
            and native_modify.StretchTool._commit is _native_stretch_commit
            and native_modify.StretchTool.preview_segments is _native_stretch_preview
            and native_edit.RotateTool._rotate is _native_rotate
            and native_edit.RotateTool.on_point is _native_rotate_on_point
            and native_edit.RotateTool.on_selection is _native_rotate_on_selection
            and native_edit.OffsetTool._emit is _native_offset_emit
            and native_edit.ScaleTool._scale is _native_scale
            and native_edit.ScaleTool.on_selection is _native_scale_on_selection
            and native_edit.ScaleTool.on_point is _native_scale_point
            and native_modify.ArrayTool._place is _native_array_place
            and native_modify.ArrayTool._take_rotate is _native_array_polar
            and native_edit.TrimTool.apply_to_entity is _native_trim_apply
            and native_edit.ExtendTool.apply_to_entity is _native_extend_apply
            and native_edit.ExtendTool.on_target_entities is _native_extend_targets
            and native_edit.ExtendTool._fence_pass is _native_extend_fence_pass
            and native_modify.BreakTool.on_point is _native_break_on_point
            and native_modify.JoinTool.on_selection is _native_join_on_selection
            and native_actions.SetPropertyCommand.do is _native_property_do
            and native_actions.SetPropertyCommand.undo is _native_property_undo
            and native_modify.MatchPropTool.start is _native_match_start
            and native_modify.MatchPropTool._take_source is _native_match_take_source
            and native_modify.MatchPropTool.on_target_entities is _native_match_targets
            and native_edit.FilletTool.on_point is _native_fillet_on_point
            and native_modify.ChamferTool.on_point is _native_chamfer_on_point
            and native_lengthen.LengthenTool.on_point is _native_lengthen_point
            and native_lengthen.LengthenTool._report is _native_lengthen_report
            and (_DELETE_CONTROLLER is None or
                 _DELETE_CONTROLLER.delete_selection is _native_delete_selection))


def enable_native_bridge(ctx):
    global _ACTIVE, _AUTO_DISABLED
    _AUTO_DISABLED = False
    if native_bridge_active():
        _enable_delete_key_bridge()
        ctx.echo(_t('MOVE/ERASE/Supr/COPY/MIRROR/STRETCH/ROTATE/OFFSET/SCALE/ARRAY/TRIM/EXTEND/BREAK/JOIN/MATCHPROP/LENGTHEN/FILLET/CHAMFER inteligentes ya activados.'))
        return
    if (native_edit.MoveTool.on_selection not in (_ORIGINAL_MOVE_SELECTION, _native_move_on_selection)
            or native_edit.MoveTool._apply not in (_ORIGINAL_MOVE, _native_move)
            or native_edit.MoveTool.preview_segments not in (_ORIGINAL_MOVE_PREVIEW, _native_move_preview)
            or native_edit.MoveTool.on_point not in (_ORIGINAL_MOVE_POINT, _native_move_point)
            or native_edit.EraseTool.on_selection not in (_ORIGINAL_ERASE, _native_erase)
            or native_edit.CopyTool._apply not in (_ORIGINAL_COPY, _native_copy)
            or native_edit.CopyTool.on_selection not in (_ORIGINAL_COPY_SELECTION, _native_copy_on_selection)
            or native_edit.CopyTool.on_point not in (_ORIGINAL_COPY_POINT, _native_copy_point)
            or native_edit.MirrorTool.on_option not in (_ORIGINAL_MIRROR_OPTION, _native_mirror_option)
            or native_edit.MirrorTool.on_selection not in (_ORIGINAL_MIRROR_SELECTION, _native_mirror_on_selection)
            or native_modify.StretchTool._commit not in (_ORIGINAL_STRETCH_COMMIT, _native_stretch_commit)
            or native_modify.StretchTool.preview_segments not in (_ORIGINAL_STRETCH_PREVIEW, _native_stretch_preview)
            or native_edit.RotateTool._rotate not in (_ORIGINAL_ROTATE, _native_rotate)
            or native_edit.RotateTool.on_point not in (_ORIGINAL_ROTATE_POINT, _native_rotate_on_point)
            or native_edit.RotateTool.on_selection not in (_ORIGINAL_ROTATE_SELECTION, _native_rotate_on_selection)
            or native_edit.OffsetTool._emit not in (_ORIGINAL_OFFSET_EMIT, _native_offset_emit)
            or native_edit.ScaleTool._scale not in (_ORIGINAL_SCALE, _native_scale)
            or native_edit.ScaleTool.on_selection not in (_ORIGINAL_SCALE_SELECTION, _native_scale_on_selection)
            or native_edit.ScaleTool.on_point not in (_ORIGINAL_SCALE_POINT, _native_scale_point)
            or native_modify.ArrayTool._place not in (_ORIGINAL_ARRAY_PLACE, _native_array_place)
            or native_modify.ArrayTool._take_rotate not in (_ORIGINAL_ARRAY_POLAR, _native_array_polar)
            or native_edit.TrimTool.apply_to_entity not in (_ORIGINAL_TRIM_APPLY,_native_trim_apply)
            or native_edit.ExtendTool.apply_to_entity not in (_ORIGINAL_EXTEND_APPLY,_native_extend_apply)
            or native_edit.ExtendTool.on_target_entities not in (_ORIGINAL_EXTEND_TARGETS,_native_extend_targets)
            or native_edit.ExtendTool._fence_pass not in (_ORIGINAL_EXTEND_FENCE_PASS,_native_extend_fence_pass)
            or native_modify.BreakTool.on_point not in (_ORIGINAL_BREAK_POINT,_native_break_on_point)
            or native_modify.JoinTool.on_selection not in (_ORIGINAL_JOIN_SELECTION,_native_join_on_selection)
            or native_actions.SetPropertyCommand.do not in (_ORIGINAL_PROPERTY_DO, _native_property_do)
            or native_actions.SetPropertyCommand.undo not in (_ORIGINAL_PROPERTY_UNDO, _native_property_undo)
            or native_modify.MatchPropTool.start not in (_ORIGINAL_MATCH_START,_native_match_start)
            or native_modify.MatchPropTool._take_source not in (_ORIGINAL_MATCH_SOURCE,_native_match_take_source)
            or native_modify.MatchPropTool.on_target_entities not in (_ORIGINAL_MATCH_TARGETS,_native_match_targets)
            or native_edit.FilletTool.on_point not in (_ORIGINAL_FILLET_POINT,_native_fillet_on_point)
            or native_modify.ChamferTool.on_point not in (_ORIGINAL_CHAMFER_POINT,_native_chamfer_on_point)
            or native_lengthen.LengthenTool.on_point not in (_ORIGINAL_LENGTHEN_POINT,_native_lengthen_point)
            or native_lengthen.LengthenTool._report not in (_ORIGINAL_LENGTHEN_REPORT,_native_lengthen_report)):
        ctx.echo(_t('No se activan comandos inteligentes: otra extension modifico los comandos.'))
        return
    native_edit.MoveTool._apply = _native_move
    native_edit.MoveTool.on_selection = _native_move_on_selection
    native_edit.MoveTool.preview_segments = _native_move_preview
    native_edit.MoveTool.on_point = _native_move_point
    native_edit.EraseTool.on_selection = _native_erase
    native_edit.CopyTool._apply = _native_copy
    native_edit.CopyTool.on_selection = _native_copy_on_selection
    native_edit.CopyTool.on_point = _native_copy_point
    native_edit.MirrorTool.on_option = _native_mirror_option
    native_edit.MirrorTool.on_selection = _native_mirror_on_selection
    native_modify.StretchTool._commit = _native_stretch_commit
    native_modify.StretchTool.preview_segments = _native_stretch_preview
    native_edit.RotateTool._rotate = _native_rotate
    native_edit.RotateTool.on_point = _native_rotate_on_point
    native_edit.RotateTool.on_selection = _native_rotate_on_selection
    native_edit.OffsetTool._emit = _native_offset_emit
    native_edit.ScaleTool._scale = _native_scale
    native_edit.ScaleTool.on_selection = _native_scale_on_selection
    native_edit.ScaleTool.on_point = _native_scale_point
    native_modify.ArrayTool._place = _native_array_place
    native_modify.ArrayTool._take_rotate = _native_array_polar
    native_edit.TrimTool.apply_to_entity = _native_trim_apply
    native_edit.ExtendTool.apply_to_entity = _native_extend_apply
    native_edit.ExtendTool.on_target_entities = _native_extend_targets
    native_edit.ExtendTool._fence_pass = _native_extend_fence_pass
    native_modify.BreakTool.on_point = _native_break_on_point
    native_modify.JoinTool.on_selection = _native_join_on_selection
    native_actions.SetPropertyCommand.do = _native_property_do
    native_actions.SetPropertyCommand.undo = _native_property_undo
    native_modify.MatchPropTool.start = _native_match_start
    native_modify.MatchPropTool._take_source = _native_match_take_source
    native_modify.MatchPropTool.on_target_entities = _native_match_targets
    native_edit.FilletTool.on_point = _native_fillet_on_point
    native_modify.ChamferTool.on_point = _native_chamfer_on_point
    native_lengthen.LengthenTool.on_point = _native_lengthen_point
    native_lengthen.LengthenTool._report = _native_lengthen_report
    _enable_delete_key_bridge()
    _ACTIVE = True
    ctx.echo(_t('MOVE/ERASE/Supr/COPY/MIRROR/STRETCH/ROTATE/OFFSET/SCALE/ARRAY/TRIM/EXTEND/BREAK/JOIN/MATCHPROP/LENGTHEN/FILLET/CHAMFER inteligentes activados. ARCHSMARTEDITOFF restaura IngeCAD.'))


def auto_enable_native_bridge(ctx):
    """Enable only from an active plugin callback, not at import time."""
    if not _AUTO_DISABLED and not native_bridge_active():
        enable_native_bridge(ctx)


def disable_native_bridge(ctx):
    global _ACTIVE, _AUTO_DISABLED
    _AUTO_DISABLED = True
    if native_edit.MoveTool._apply is _native_move:
        native_edit.MoveTool._apply = _ORIGINAL_MOVE
    if native_edit.MoveTool.on_selection is _native_move_on_selection:
        native_edit.MoveTool.on_selection = _ORIGINAL_MOVE_SELECTION
    if native_edit.MoveTool.preview_segments is _native_move_preview:
        native_edit.MoveTool.preview_segments = _ORIGINAL_MOVE_PREVIEW
    if native_edit.MoveTool.on_point is _native_move_point:
        native_edit.MoveTool.on_point = _ORIGINAL_MOVE_POINT
    if native_edit.EraseTool.on_selection is _native_erase:
        native_edit.EraseTool.on_selection = _ORIGINAL_ERASE
    if native_edit.CopyTool._apply is _native_copy:
        native_edit.CopyTool._apply = _ORIGINAL_COPY
    if native_edit.CopyTool.on_selection is _native_copy_on_selection:
        native_edit.CopyTool.on_selection = _ORIGINAL_COPY_SELECTION
    if native_edit.CopyTool.on_point is _native_copy_point:
        native_edit.CopyTool.on_point = _ORIGINAL_COPY_POINT
    if native_edit.MirrorTool.on_option is _native_mirror_option:
        native_edit.MirrorTool.on_option = _ORIGINAL_MIRROR_OPTION
    if native_edit.MirrorTool.on_selection is _native_mirror_on_selection:
        native_edit.MirrorTool.on_selection = _ORIGINAL_MIRROR_SELECTION
    if native_modify.StretchTool._commit is _native_stretch_commit:
        native_modify.StretchTool._commit = _ORIGINAL_STRETCH_COMMIT
    if native_modify.StretchTool.preview_segments is _native_stretch_preview:
        native_modify.StretchTool.preview_segments = _ORIGINAL_STRETCH_PREVIEW
    if native_edit.RotateTool._rotate is _native_rotate:
        native_edit.RotateTool._rotate = _ORIGINAL_ROTATE
    if native_edit.RotateTool.on_point is _native_rotate_on_point:
        native_edit.RotateTool.on_point = _ORIGINAL_ROTATE_POINT
    if native_edit.RotateTool.on_selection is _native_rotate_on_selection:
        native_edit.RotateTool.on_selection = _ORIGINAL_ROTATE_SELECTION
    if native_edit.OffsetTool._emit is _native_offset_emit:
        native_edit.OffsetTool._emit = _ORIGINAL_OFFSET_EMIT
    if native_edit.ScaleTool._scale is _native_scale:
        native_edit.ScaleTool._scale = _ORIGINAL_SCALE
    if native_edit.ScaleTool.on_selection is _native_scale_on_selection:
        native_edit.ScaleTool.on_selection = _ORIGINAL_SCALE_SELECTION
    if native_edit.ScaleTool.on_point is _native_scale_point:
        native_edit.ScaleTool.on_point = _ORIGINAL_SCALE_POINT
    if native_modify.ArrayTool._place is _native_array_place:
        native_modify.ArrayTool._place = _ORIGINAL_ARRAY_PLACE
    if native_modify.ArrayTool._take_rotate is _native_array_polar:
        native_modify.ArrayTool._take_rotate = _ORIGINAL_ARRAY_POLAR
    if native_edit.TrimTool.apply_to_entity is _native_trim_apply:
        native_edit.TrimTool.apply_to_entity = _ORIGINAL_TRIM_APPLY
    if native_edit.ExtendTool.apply_to_entity is _native_extend_apply:
        native_edit.ExtendTool.apply_to_entity = _ORIGINAL_EXTEND_APPLY
    if native_edit.ExtendTool.on_target_entities is _native_extend_targets:
        native_edit.ExtendTool.on_target_entities = _ORIGINAL_EXTEND_TARGETS
    if native_edit.ExtendTool._fence_pass is _native_extend_fence_pass:
        native_edit.ExtendTool._fence_pass = _ORIGINAL_EXTEND_FENCE_PASS
    if native_modify.BreakTool.on_point is _native_break_on_point:
        native_modify.BreakTool.on_point = _ORIGINAL_BREAK_POINT
    if native_modify.JoinTool.on_selection is _native_join_on_selection:
        native_modify.JoinTool.on_selection = _ORIGINAL_JOIN_SELECTION
    if native_actions.SetPropertyCommand.do is _native_property_do:
        native_actions.SetPropertyCommand.do = _ORIGINAL_PROPERTY_DO
    if native_actions.SetPropertyCommand.undo is _native_property_undo:
        native_actions.SetPropertyCommand.undo = _ORIGINAL_PROPERTY_UNDO
    if native_modify.MatchPropTool.start is _native_match_start:
        native_modify.MatchPropTool.start = _ORIGINAL_MATCH_START
    if native_modify.MatchPropTool._take_source is _native_match_take_source:
        native_modify.MatchPropTool._take_source = _ORIGINAL_MATCH_SOURCE
    if native_modify.MatchPropTool.on_target_entities is _native_match_targets:
        native_modify.MatchPropTool.on_target_entities = _ORIGINAL_MATCH_TARGETS
    if native_edit.FilletTool.on_point is _native_fillet_on_point:
        native_edit.FilletTool.on_point = _ORIGINAL_FILLET_POINT
    if native_modify.ChamferTool.on_point is _native_chamfer_on_point:
        native_modify.ChamferTool.on_point = _ORIGINAL_CHAMFER_POINT
    if native_lengthen.LengthenTool.on_point is _native_lengthen_point:
        native_lengthen.LengthenTool.on_point = _ORIGINAL_LENGTHEN_POINT
    if native_lengthen.LengthenTool._report is _native_lengthen_report:
        native_lengthen.LengthenTool._report = _ORIGINAL_LENGTHEN_REPORT
    _disable_delete_key_bridge()
    _ACTIVE = False
    ctx.echo(_t('MOVE/ERASE/Supr/COPY/MIRROR/STRETCH/ROTATE/OFFSET/SCALE/ARRAY/TRIM/EXTEND/BREAK/JOIN/MATCHPROP/LENGTHEN/FILLET/CHAMFER originales restaurados.'))
