# SPDX-License-Identifier: GPL-3.0-or-later
"""A mouse-transparent live readout shared by plan tools."""


class CursorCounter:
    counter_stages = ('end',)

    def _start_counter(self):
        # A viewport child, not a DXF entity and not a focusable input.
        try:
            from PySide6.QtCore import Qt, QTimer
            from PySide6.QtWidgets import QLabel
        except ImportError:
            return
        host = getattr(self.ctx.services, 'window', None)
        viewport = getattr(host, 'viewport', None)
        if viewport is None:
            return
        label = QLabel(viewport)
        label.setAttribute(Qt.WA_TransparentForMouseEvents)
        label.setFocusPolicy(Qt.NoFocus)
        label.setTextFormat(Qt.RichText)
        label.setStyleSheet('QLabel {background: #f3f1ee; color: #35312e; '
                            'border: 1px solid #b8b1a9; border-radius: 4px; '
                            'padding: 8px; font-size: 11px;}')
        label.hide()
        self._counter = label
        timer = QTimer(label)
        timer.setInterval(40)
        timer.timeout.connect(self._update_counter)
        self._counter_timer = timer
        timer.start()
        self._update_counter()

    def _update_counter(self):
        label = self._counter
        if label is None:
            return
        try:
            from PySide6.QtGui import QCursor
            from PySide6.QtWidgets import QApplication
            manager = self.ctx.services
            host = manager.window
            viewport = host.viewport
            if (self._stage not in self.counter_stages or manager.tool is not self or
                    getattr(host, 'document', None) is not self._doc):
                self._stop_counter()
                return
            pos = viewport.mapFromGlobal(QCursor.pos())
            raw = getattr(manager, '_cursor', None)
            if (raw is None or not viewport.isVisible() or
                    not viewport.rect().contains(pos) or
                    not viewport.underMouse() or
                    getattr(viewport, '_cursor', None) is None or
                    getattr(viewport, '_panning', False) or
                    QApplication.activeModalWidget() is not None):
                label.hide()
                return
            html = self._counter_text(manager.resolved_point(*raw))
            if label.text() != html:
                label.setText(html)
                label.adjustSize()
            # Prefer above/right so the native dynamic-input box below/right
            # remains accessible; flip at the viewport edges.
            x = pos.x()+18
            y = pos.y()-label.height()-14
            if x+label.width() > viewport.width():
                x = pos.x()-label.width()-18
            if y < 0:
                y = pos.y()+18
            x = max(0, min(x, viewport.width()-label.width()))
            y = max(0, min(y, viewport.height()-label.height()))
            if label.x() != x or label.y() != y:
                label.move(x, y)
            if not label.isVisible():
                label.show()
                label.raise_()
        except RuntimeError:
            # Qt may already have destroyed the viewport on document close.
            self._stop_counter()

    def _stop_counter(self):
        timer, label = self._counter_timer, self._counter
        self._counter_timer = self._counter = None
        try:
            if timer is not None:
                timer.stop()
            if label is not None:
                label.hide()
                label.deleteLater()
        except RuntimeError:
            pass
