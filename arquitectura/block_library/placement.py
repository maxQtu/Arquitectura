# SPDX-License-Identifier: GPL-3.0-or-later
"""Live DXF block placement with mouse-modifier rotation and mirror.

Extends IngeCAD 0.8's INSERT so its normal undo/attribute/OSNAP workflow
continues to be used. The library and double-click copy share a translated
preview of a virtual INSERT.
"""
from ..textos import _t
import math

from ..tools_pillars import _pillar_reference_line
from ..tools_helplines import _project_to_line
from ..tools import _report
from .model import insertion_layer

try:
    from PySide6.QtCore import QObject, QEvent, Qt
    from PySide6.QtWidgets import QWidget
except ModuleNotFoundError:
    # The geometry engine / headless tests do not depend on a GUI. The
    # viewport filter is only instantiated in INGECAD with PySide6 present.
    QObject = object
    QEvent = Qt = QWidget = None
from tools.blocks import InsertTool


class LibraryInsertTool(InsertTool):
    # The panel configures these once before starting the registered tool.
    _next_scale = 1.0
    _next_rotation = 0.0
    _next_explode = False
    _next_mirror = False
    _next_record = None

    @classmethod
    def reset_preset(cls):
        cls._next_scale = 1.0
        cls._next_rotation = 0.0
        cls._next_explode = False
        cls._next_mirror = False
        cls._next_record = None

    def start(self):
        cls = type(self)
        scale, rotation, explode, mirror, record = (cls._next_scale, cls._next_rotation,
            cls._next_explode, cls._next_mirror, cls._next_record)
        cls.reset_preset()
        super().start()
        self.name = 'BLIBPLACE'
        document = self._document()
        self._insertion_layer = (insertion_layer(document.doc, self._block_name)
                                 if document is not None else '0')
        self._xscale = max(0.001, float(scale))
        self._yscale = self._xscale
        self._rotation = float(rotation)
        self._explode = bool(explode)
        self._record = record
        self._free_rotation = self._rotation
        self._reference = None
        self._choosing_reference = False
        self.entity_picker = False
        self._mirrored = bool(mirror)
        if self._mirrored:
            self._xscale = -self._xscale
        from ..tools_lines import _install_wall_axis_tab
        _install_wall_axis_tab(getattr(self.ctx.services, 'window', None))
        if self._block_name and self._await is None:
            self._placement_prompt()

    def _placement_prompt(self):
        self.prompt('Specify insertion point [Align/Free/Scale/Rotate] (Tab rotates 45 degrees; Shift+Tab mirrors; Enter ends):')

    def _can_toggle(self):
        return bool(self._block_name and self._point is None and self._await is None
                    and not self._choosing_reference and not self._text_state)

    def cycle_library_option(self):
        return self.rotate_step()

    def cycle_library_mirror(self):
        return self.toggle_mirror()

    def _pick_reference(self, point):
        picker = getattr(self.ctx.services, 'pick_entity', None)
        entity = picker(point) if callable(picker) else None
        reference = _pillar_reference_line(entity, point)
        _anchor, direction = reference
        # Native INSERT adds UCS degrees when committing a rotation; the
        # selected line is expressed in world coordinates, so subtract UCS.
        angle = math.degrees(math.atan2(direction[1], direction[0]))
        rotation = (angle - self.ucs().degrees) % 360.0
        self._reference = reference
        self._rotation = rotation
        self._choosing_reference = False
        self.entity_picker = False
        self.ctx.echo(_t('Biblioteca DXF: bloque alineado con la referencia.'))
        self._placement_prompt()

    def _placement_point(self, point):
        if self._reference is None:
            return point
        anchor, direction = self._reference
        projected, _direction = _project_to_line(point, anchor, direction)
        return projected

    def placement_preview_key(self):
        if (not self._block_name or self._point is not None or self._await is not None
                or self._choosing_reference):
            return None
        return (self._block_name, self._xscale, self._yscale,
                self._rotation, self.ucs().degrees, self._insertion_layer)

    def placement_preview_point(self, point):
        return self._placement_point(point)

    def ortho_applies(self):
        return self._reference is None and not self._choosing_reference

    def on_point(self, point):
        if self._choosing_reference:
            try:
                self._pick_reference(point)
            except (ValueError, TypeError, AttributeError) as exc:
                _report(self.ctx, ValueError(str(exc)))
            return
        if self._point is None and self._await is None and self._reference is not None:
            try:
                point = self._placement_point(point)
            except (ValueError, TypeError, AttributeError) as exc:
                _report(self.ctx, ValueError(str(exc)))
                return
        super().on_point(point)

    def on_enter(self):
        if self._choosing_reference:
            self._choosing_reference = False
            self.entity_picker = False
            self._placement_prompt()
            return
        super().on_enter()

    def _insert(self):
        """Insert another copy without finishing BLIBPLACE.

        The native INSERT implementation calls ``ctx.finish()`` after each
        insertion.  The library instead stays in point-picking mode until Esc,
        preserving the selected block and its transform for the next copy.
        Each placed INSERT is still its own undoable native command.
        """
        from core import actions, attributes as att

        rotation = self._rotation + self.ucs().degrees
        yscale = self._xscale if self._yscale is None else self._yscale
        if self._attdefs:
            command = att.insert_block_with_attribs(
                self._block_name, self._point, self._xscale,
                yscale, rotation, self._values,
            )
        else:
            command = actions.insert_block(
                self._block_name, self._point, self._xscale,
                yscale, rotation,
            )
        # Both native INSERT factories return AddEntityCommand, whose layer
        # overrides $CLAYER without changing the user's current layer.
        command.layer = self._insertion_layer
        if self._explode:
            from .exploded_insert import ExplodedLibraryInsert
            command = ExplodedLibraryInsert(command)
        try:
            self.ctx.execute(command)
        except Exception as exc:
            if not self._explode:
                raise
            _report(self.ctx, ValueError(str(exc)))
        else:
            # Persist the actual successful transform, never a cancelled preview.
            # Settings are ancillary: a failed preference write must not turn a
            # completed drawing command into a failed placement.
            if self._record is not None:
                try:
                    self._record(abs(self._xscale), self._rotation, self._mirrored)
                except Exception:
                    self._record = None
                    self.ctx.echo(_t('Biblioteca DXF: no se pudieron guardar las preferencias de inserción.'))
        # Keep INSERT's selected block and current scale, rotation and mirror;
        # only per-copy insertion-point / attribute state is reset.
        self._point = None
        self._attdefs = []
        self._values = {}
        self._queue = []
        self._verify_pass = False
        self._text_state = False
        self.entity_picker = False
        self._placement_prompt()

    def preview_entities(self, cursor):
        if (not self._block_name or self._point is not None or self._await is not None
                or self._choosing_reference):
            return []
        try:
            cursor = self._placement_point(cursor)
        except (ValueError, TypeError, AttributeError):
            return []
        document = self._document()
        if document is None:
            return []
        from ezdxf.entities import factory
        try:
            entity = factory.new('INSERT', dxfattribs={
                'name': self._block_name,
                'layer': self._insertion_layer,
                'insert': (cursor[0], cursor[1], 0),
                'xscale': self._xscale,
                'yscale': self._yscale if self._yscale is not None else self._xscale,
                'rotation': self._rotation + self.ucs().degrees,
            }, doc=document.doc)
            return [entity]
        except Exception:
            return []

    def rotate_step(self):
        if not self._can_toggle():
            return False
        self._rotation = (self._rotation + 45) % 360
        if self._reference is None:
            self._free_rotation = self._rotation
        self.ctx.echo(_t('Biblioteca DXF: giro {a0:g} grados.', a0=self._rotation))
        return True

    def toggle_mirror(self):
        if not self._can_toggle():
            return False
        self._mirrored = not self._mirrored
        self._xscale = -abs(self._xscale) if self._mirrored else abs(self._xscale)
        # Explicit Y scale keeps the flip on the local X axis rather than
        # turning both axes negative (which would be a 180-degree rotation).
        self._yscale = abs(self._yscale if self._yscale is not None else self._xscale)
        self.ctx.echo(_t('Biblioteca DXF: simetría activada.') if self._mirrored
                      else _t('Biblioteca DXF: simetría desactivada.'))
        return True

    def on_option(self, text):
        choice = self.option(text)
        if (self._await is None and self._point is None and not self._text_state):
            if self._choosing_reference:
                if choice == 'F':
                    self._choosing_reference = False
                    self._reference = None
                    self._rotation = self._free_rotation
                    self.entity_picker = False
                    self._placement_prompt()
                    return True
                return False
            if choice == 'A':
                self._choosing_reference = True
                self.entity_picker = True
                self.prompt('Select a straight line, wall face or polyline edge [Free]:')
                return True
            if choice == 'F':
                self._reference = None
                self._rotation = self._free_rotation
                self.entity_picker = False
                self._placement_prompt()
                return True
        if self._await in ('scale', 'rotate') and not self._text_state:
            try:
                value = float(text)
            except (TypeError, ValueError):
                return False
            if not math.isfinite(value) or (self._await == 'scale' and not .001 <= value <= 100000):
                self.ctx.echo(_t('Biblioteca DXF: escala o giro fuera de rango.'))
                return True
        result = super().on_option(text)
        # After entering a new numeric Scale, keep Y the same magnitude and
        # preserve an active mirror; native INSERT otherwise leaves Y stale.
        if result and self._await is None and self._point is None and hasattr(self, '_mirrored'):
            self._xscale = -abs(self._xscale) if self._mirrored else abs(self._xscale)
            self._yscale = abs(self._xscale)
            self._rotation %= 360.0
            if self._reference is None:
                self._free_rotation = self._rotation
            self._placement_prompt()
        return result


class PlacementKeys(QObject):
    """Modifier-click handler active only during Biblioteca block placement.

    Unlike the standalone plugin, do not install an application-wide event
    filter: other tools (especially Arquitectura room picking) must never be
    affected by opening the library. Install only on the drawing viewport and
    its current child widgets, and remove as soon as placement finishes.
    """

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self._consuming_click = False
        self._watched = []
        self._controller = getattr(window, 'tools', None)
        self._tool = self._current_tool()
        self._block_preview = None
        self._native_preview = getattr(self._controller, '_sync_preview', None)
        self._native_clear_preview = getattr(self._controller, '_clear_preview', None)
        if self._native_preview is not None and self._native_clear_preview is not None:
            self._controller._sync_preview = self._sync_preview
            self._controller._clear_preview = self._clear_preview
        if isinstance(self._tool, LibraryInsertTool):
            self._install()
        changed = getattr(self._controller, 'changed', None)
        if changed is not None:
            changed.connect(self._check_finished)

    def _install(self):
        viewport = getattr(self.window, 'viewport', None)
        if viewport is None:
            return
        self._watched = [viewport, *viewport.findChildren(QWidget)]
        for widget in self._watched:
            widget.installEventFilter(self)

    def uninstall(self):
        if getattr(self._controller, '_sync_preview', None) == self._sync_preview:
            self._controller._sync_preview = self._native_preview
            self._controller._clear_preview = self._native_clear_preview
        self._drop_block_preview()
        for widget in self._watched:
            try:
                widget.removeEventFilter(self)
            except RuntimeError:  # viewport destroyed during a document close
                pass
        self._watched.clear()
        signal = getattr(self._controller, 'changed', None)
        if signal is not None:
            try:
                signal.disconnect(self._check_finished)
            except (RuntimeError, TypeError):
                pass
        if getattr(self.window, '_blocklib_placement_keys', None) is self:
            self.window._blocklib_placement_keys = None
        self.deleteLater()

    def _drop_block_preview(self):
        cached, self._block_preview = self._block_preview, None
        viewport = getattr(self.window, 'viewport', None)
        if cached is not None and getattr(viewport, '_ghost_scene', None) is cached[1]:
            viewport.set_ghost_scene(None)

    def _clear_preview(self):
        self._drop_block_preview()
        self._native_clear_preview()

    def _sync_preview(self, x, y):
        from core.window_colors import signature
        from render.backend import build_scene_for_entities

        tool = self._current_tool()
        document = self.window.document
        controller, viewport = self._controller, self.window.viewport
        transform = tool.placement_preview_key() if tool is self._tool and tool is not None else None
        if transform is None or document is None or controller._ghost_on:
            self._drop_block_preview()
            return self._native_preview(x, y)

        raw = controller.resolved_point(x, y)
        canvas = controller.canvas_space()
        key = (tool, document, document.revision, controller._flatten,
               getattr(canvas, 'name', None), signature(), transform)
        try:
            point = tool.placement_preview_point(raw)
            if self._block_preview is None or self._block_preview[0] != key:
                entities = tool.preview_entities(raw)
                if not entities:
                    self._drop_block_preview()
                    return
                scene = build_scene_for_entities(document, entities, controller._flatten, canvas)
                self._native_clear_preview()
                viewport.set_ghost_scene(scene)
                self._block_preview = (key, scene, point)
            _, _, (sx, sy) = self._block_preview
            viewport.set_ghost_offset(point[0] - sx, point[1] - sy)
        except (ValueError, TypeError, AttributeError, ArithmeticError):
            self._drop_block_preview()
            self._native_preview(x, y)

    def _current_tool(self):
        return getattr(self._controller, 'tool', None)

    def _check_finished(self):
        if self._current_tool() is not self._tool:
            self.uninstall()

    def eventFilter(self, watched, event):
        # All room tools and every other command use the native mouse handler.
        tool = self._current_tool()
        if not isinstance(tool, LibraryInsertTool):
            return False
        kind = event.type()
        if kind not in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
            return False
        if event.button() != Qt.LeftButton:
            return False
        if kind == QEvent.MouseButtonRelease and self._consuming_click:
            self._consuming_click = False
            return True
        if kind != QEvent.MouseButtonPress:
            return False
        mods = event.modifiers()
        if mods == Qt.ControlModifier:
            changed = tool.rotate_step()
        elif mods == Qt.ShiftModifier:
            changed = tool.toggle_mirror()
        else:
            return False
        if changed:
            self._consuming_click = True
            self._redraw()
            return True
        return False

    def _redraw(self):
        viewport = getattr(self.window, 'viewport', None)
        if viewport is not None:
            viewport.update()
        controller = self._controller
        if controller is not None:
            preview = getattr(controller, '_preview_now', None)
            if preview is not None:
                preview()
            controller.changed.emit()


def install_placement_keys(window):
    previous = getattr(window, '_blocklib_placement_keys', None)
    if previous is not None:
        previous.uninstall()
    tool = getattr(getattr(window, 'tools', None), 'tool', None)
    if not callable(getattr(tool, 'placement_preview_key', None)):
        return None
    handler = PlacementKeys(window)
    window._blocklib_placement_keys = handler
    return handler
