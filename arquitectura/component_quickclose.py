# SPDX-License-Identifier: GPL-3.0-or-later
"""Double-click OUTSIDE an Arquitectura component to save and leave BEDIT.

IngeCAD 0.8.0 offers the object double-click hook to plugins, but not an empty
canvas double-click hook. A lightweight Qt event filter on the viewport is the
minimal extension: it runs before MainWindow.on_canvas_double_click(), and
consumes *only* a left double-click outside the SAME visible dashed frame.
Normal blocks, inner double-clicks and other mouse gestures are untouched.
No core files need patching, and no DXF data are added by this UI feature.
"""
from __future__ import annotations
from .textos import _t

from .component_context import (
    component_bounds, point_outside_component_frame,
)
from .components import _name_of_block


def active_component_session(host):
    """(document, session, name) iff BEDIT is editing our named component."""
    document = getattr(host, "document", None)
    session = getattr(host, "_block_session", None)
    if document is None or session is None:
        return None
    name = getattr(session, "name", None)
    if not name or getattr(document, "edit_block", None) != name:
        return None
    try:
        block = document.doc.blocks.get(name)
        if block is None or _name_of_block(block) is None:
            return None
    except (AttributeError, ValueError, KeyError, TypeError):
        return None
    return document, session, name


def sync_component_edit_controls(host):
    """Hide the native BSAVE/BCLOSE toolbar ONLY for our component editor.

    Commands remain registered for keyboard fallback; normal BEDIT sessions
    continue to show the IngeCAD toolbar as usual.
    """
    active = active_component_session(host)
    if active is not None:
        bar = getattr(host, "_blockedit_toolbar", None)
        if bar is not None:
            bar.setVisible(False)
    return active is not None


def install_component_exit_filter(host):
    """Install once on this window's viewport, lazy-importing PySide6."""
    try:
        from PySide6.QtCore import QObject, QEvent, Qt, QTimer
        from PySide6.QtWidgets import QWidget
    except ImportError:
        return None
    viewport = getattr(host, "viewport", None)
    if not isinstance(viewport, QWidget) or not hasattr(viewport, "view"):
        return None
    old = getattr(host, "_arquitectura_component_exit_filter", None)
    if old is not None:
        if old.target is viewport:
            return old
        try:
            old.target.removeEventFilter(old)
            old.deleteLater()
        except RuntimeError:
            pass

    class _OutsideDoubleClickFilter(QObject):
        def __init__(self, window, target):
            super().__init__(window)
            self.window = window
            self.target = target
            self.identity = None
            self.last_bounds = None
            self.pending = None
            target.installEventFilter(self)

        def _frame_bounds(self, active):
            document, session, name = active
            identity = (document, session)
            if self.identity != identity:
                self.identity = identity
                self.last_bounds = None
            state = getattr(self.window, "_arquitectura_component_context", None)
            if (state is not None and state.document is document
                    and state.name == name and state.frame_entity_bounds is not None):
                # Use exactly the bounds of the border currently drawn.
                self.last_bounds = state.frame_entity_bounds
            else:
                current = component_bounds(document, name)
                if current is not None:
                    self.last_bounds = current
            return self.last_bounds

        def eventFilter(self, watched, event):  # noqa: N802 -- Qt API
            if watched is not self.target or event.type() != QEvent.Type.MouseButtonDblClick:
                return False
            if event.button() != Qt.MouseButton.LeftButton:
                return False
            active = active_component_session(self.window)
            if active is None:
                self.identity = None
                self.last_bounds = None
                return False
            if self.pending is not None:
                return True
            pos = event.position()
            wx, wy = self.target.view.screen_to_world(pos.x(), pos.y())
            if not point_outside_component_frame((wx, wy), self._frame_bounds(active)):
                return False
            # Consume the double-click so the native editor cannot also
            # start editing an object. Defer the close until Qt finishes the
            # mouse event, and recheck document/session identity at dispatch.
            document, session, _name = active
            self.pending = (document, session)
            QTimer.singleShot(0, lambda: self._save_and_close(document, session))
            return True

        def _save_and_close(self, document, session):
            if self.pending != (document, session):
                return
            self.pending = None
            active = active_component_session(self.window)
            if active is None or active[0] is not document or active[1] is not session:
                return
            # _invoke_command cancels an unfinished drawing gesture, then
            # runs our existing BSAVE + BCLOSE wrapper. This saves without
            # the native three-button Save/Discard/Cancel modal dialog.
            try:
                self.window._invoke_command("ARCHCLOSECOMPONENT")
            except (AttributeError, RuntimeError, ValueError) as exc:
                command_line = getattr(self.window, "command_line", None)
                if command_line is not None:
                    command_line.echo(_t("No se pudo cerrar el componente: ") + _t(str(exc)))

    guard = _OutsideDoubleClickFilter(host, viewport)
    host._arquitectura_component_exit_filter = guard  # keep QObject alive
    return guard
