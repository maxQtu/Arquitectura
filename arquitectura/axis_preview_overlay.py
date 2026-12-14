# SPDX-License-Identifier: GPL-3.0-or-later
"""Non-destructive Qt overlay for live axis-wall grip previews (IngeCAD 0.8).

The overlay is a transparent child of the host viewport. It never creates DXF
entities, grabs the mouse or changes the document. Qt is loaded lazily so
headless geometry checks work without PySide6.
"""
from __future__ import annotations


def projected_segments(frame, view):
    """Convert the preview frame to viewport pixels using IngeCAD's view."""
    if frame is None:
        return ()
    convert = view.world_to_screen
    return tuple((tuple(convert(*a)), tuple(convert(*b))) for a, b in frame.segments)


_OVERLAY = None
_HANDLER = None


def install_axis_preview_overlay(host, handler):
    """Attach once per active viewport, without intercepting native CAD input."""
    global _OVERLAY, _HANDLER
    try:
        from PySide6.QtCore import QObject, QEvent, Qt
        from PySide6.QtGui import QPainter, QPen, QColor
        from PySide6.QtWidgets import QApplication, QWidget
    except ImportError:
        return None

    viewport = getattr(host, 'viewport', None)
    if not isinstance(viewport, QWidget) or not hasattr(viewport, 'view'):
        return None
    if _OVERLAY is not None:
        try:
            if _OVERLAY.parentWidget() is viewport:
                _HANDLER = handler
                handler.on_preview = _OVERLAY.show_frame
                return _OVERLAY
            _OVERLAY.dispose()
        except RuntimeError:
            pass
        if _HANDLER is not None:
            _HANDLER.on_preview = None
        _OVERLAY = None
        _HANDLER = None
    class AxisPreviewOverlay(QWidget):
        def __init__(self, target):
            super().__init__(target)
            self.frame = None
            self.target = target
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.setGeometry(target.rect())
            self.hide()
            target.installEventFilter(self)
            app = QApplication.instance()
            if app is not None:
                app.installEventFilter(self)
                self._app = app
            else:
                self._app = None

        def dispose(self):
            self.clear()
            try:
                self.target.removeEventFilter(self)
                if self._app is not None:
                    self._app.removeEventFilter(self)
            except RuntimeError:
                pass
            self.setParent(None)
            self.deleteLater()

        def clear(self):
            self.frame = None
            self.hide()
            self.update()

        def show_frame(self, frame):
            if frame is None:
                self.clear()
                return
            self.frame = frame
            self.setGeometry(self.target.rect())
            self.raise_()
            self.show()
            self.update()

        def eventFilter(self, watched, event):
            kind = event.type()
            if watched is self.target and kind == QEvent.Type.Resize:
                self.setGeometry(self.target.rect())
            if self.frame is not None and kind == QEvent.Type.KeyPress:
                if event.key() == Qt.Key.Key_Escape:
                    if _HANDLER is not None:
                        _HANDLER.cancel_preview()
                    else:
                        self.clear()
            # Never consume: Esc and all mouse events must reach native CAD.
            return False

        def paintEvent(self, event):
            if self.frame is None:
                return
            painter = QPainter(self)
            try:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                painter.setPen(QPen(QColor(13, 169, 227, 230), 2,
                                    Qt.PenStyle.DashLine))
                for a, b in projected_segments(self.frame, self.target.view):
                    painter.drawLine(round(a[0]), round(a[1]),
                                     round(b[0]), round(b[1]))
                painter.setPen(QPen(QColor(255, 168, 42, 240), 1))
                a = self.target.view.world_to_screen(*self.frame.axis_start)
                b = self.target.view.world_to_screen(*self.frame.axis_end)
                painter.drawLine(round(a[0]), round(a[1]),
                                 round(b[0]), round(b[1]))
            finally:
                painter.end()

    _OVERLAY = AxisPreviewOverlay(viewport)
    _HANDLER = handler
    handler.on_preview = _OVERLAY.show_frame
    return _OVERLAY


def clear_axis_preview():
    if _HANDLER is not None:
        _HANDLER.cancel_preview()
    elif _OVERLAY is not None:
        try:
            _OVERLAY.clear()
        except RuntimeError:
            pass


def uninstall_axis_preview_overlay():
    """Detach a user-enabled overlay and restore the normal grip callback."""
    global _OVERLAY, _HANDLER
    handler, overlay = _HANDLER, _OVERLAY
    # Unhook before destroying the widget: Qt destruction may send callbacks.
    _HANDLER = None
    _OVERLAY = None
    if handler is not None:
        handler.on_preview = None
        handler.last_preview = None
        handler._active_entity = None
        handler._preview_cache.clear()
    if overlay is not None:
        try:
            overlay.dispose()
        except RuntimeError:
            pass
