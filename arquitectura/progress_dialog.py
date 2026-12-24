# SPDX-License-Identifier: GPL-3.0-or-later
"""Modal progress dialog for slow regenerations.

The work itself stays on the GUI thread (the host document is not
thread-safe); the dialog is repainted between phases with
processEvents excluding user input, so the user sees what is happening
without being able to start another command meanwhile.
"""


def parent_window(ctx):
    """Main window from either context flavour the host hands us."""
    host = getattr(ctx, 'host', None)
    if host is not None and hasattr(host, 'windowTitle'):
        return host
    window = getattr(getattr(ctx, 'services', None), 'window', None)
    if window is not None:
        return window
    return host


class Progress:
    """Progress dialog with phase text and, when known, a percentage.

    total=None gives an indeterminate (busy) bar. report(step, text)
    matches the callback automatic_views_2d already uses; phase(text,
    fraction) reports by fraction of the whole job.
    """

    def __init__(self, parent, title, total=None):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import (QApplication, QDialog, QLabel,
                                       QProgressBar, QVBoxLayout)
        self._app = QApplication
        self.dialog = QDialog(
            parent,
            Qt.WindowType.Dialog | Qt.WindowType.CustomizeWindowHint
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowStaysOnTopHint)
        self.dialog.setWindowTitle(title)
        self.dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.dialog.setMinimumWidth(380)
        layout = QVBoxLayout(self.dialog)
        self.status = QLabel('Preparando…')
        layout.addWidget(self.status)
        self.bar = QProgressBar()
        self.total = total
        if total:
            self.bar.setRange(0, 100)
            self.bar.setValue(0)
        else:
            self.bar.setRange(0, 0)
        layout.addWidget(self.bar)
        self._cursor = False

    def __enter__(self):
        from PySide6.QtCore import Qt
        # Show, bring to front and force a paint before any heavy work:
        # after the modal notice box closes, a plain show()+processEvents
        # can leave the dialog unpainted/behind until the next phase.
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()
        self._app.setOverrideCursor(Qt.CursorShape.WaitCursor)
        self._cursor = True
        self._paint()
        return self

    def _paint(self):
        self.status.repaint()
        self.bar.repaint()
        self.dialog.repaint()
        self._pump()
        self.dialog.repaint()

    def __exit__(self, *exc):
        self.dialog.close()
        if self._cursor:
            self._app.restoreOverrideCursor()
            self._cursor = False
        return False

    def _pump(self):
        from PySide6.QtCore import QEventLoop
        self._app.processEvents(
            QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)

    def phase(self, text, fraction=None):
        self.status.setText(text)
        if fraction is not None and self.total:
            self.bar.setRange(0, 100)
            self.bar.setValue(max(0, min(100, round(fraction * 100))))
        self._paint()

    def report(self, step, text):
        """Callback shape used by automatic_views_2d._build/export."""
        if self.total:
            self.phase(text, step / self.total)
        else:
            self.phase(text)
