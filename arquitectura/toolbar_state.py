# SPDX-License-Identifier: GPL-3.0-or-later
"""Keep the user's IngeCAD toolbar arrangement across application restarts.

This incorporates the original 0.7.0 toolbar-state fix into Arquitectura for
IngeCAD 0.8.0.  IngeCAD 0.8.0 stores toolbar *visibility*, but not the complete
QMainWindow layout (areas, rows, order and floating toolbar geometry).

The original QSettings key and QMainWindow state version are deliberately kept
so older Arquitectura layouts continue to be usable after upgrading. New
installations start from the dev193.20 profile.
"""
from __future__ import annotations

_SETTING = "plugins/arquitectura/mainwindow_state"
_STATE_VERSION = 1


def install_toolbar_state_persistence(host) -> None:
    """Attach exactly one layout guard, after Arquitectura's bars exist.

    Called from the normal document-open hook (new documents included).  Qt's
    restoreState needs all named toolbars to be created, so restoration is
    deferred until the current event loop has finished constructing the UI.
    """
    if host is None or getattr(host, "_arquitectura_toolbar_state_guard", None) is not None:
        return
    try:
        from PySide6.QtCore import QEvent, QObject, QSettings, QTimer, Qt
        from PySide6.QtWidgets import QApplication, QToolBar
    except ImportError:
        return

    class _Guard(QObject):
        def __init__(self, window):
            super().__init__(window)
            self.window = window
            self.restored = False

        def _has_our_toolbar(self):
            # An unloaded Arquitectura toolbar must not overwrite the last
            # complete layout with an incomplete layout at shutdown.
            return "arquitectura" in getattr(self.window, "_plugin_toolbars", {})

        def save(self):
            window = self.window
            if window is None or not self._has_our_toolbar():
                return False
            if not hasattr(window, "saveState"):
                return False
            QSettings().setValue(_SETTING, window.saveState(_STATE_VERSION))
            return True

        def restore(self):
            if self.restored:
                return False
            window = self.window
            if window is None or not self._has_our_toolbar():
                return False
            if not hasattr(window, "restoreState"):
                return False
            settings = QSettings()
            state = settings.value(_SETTING)
            if not state:
                from .startup_profile import apply_first_run_layout
                result = apply_first_run_layout(window, settings, QToolBar, Qt)
                self.restored = result
                return result
            # Existing (even invalid) state is never replaced with the new
            # profile on startup. Qt owns restoration of saved arrangements.
            result = bool(window.restoreState(state, _STATE_VERSION))
            self.restored = result
            return result

        def eventFilter(self, watched, event):  # noqa: N802 - Qt API
            if watched is self.window and event.type() == QEvent.Close:
                self.save()
            return False

    guard = _Guard(host)
    # Seed before the icon manager schedules its own zero-timeout timer. Qt
    # does not guarantee the execution order of two zero-timeout timers.
    settings = QSettings()
    if guard._has_our_toolbar() and not settings.value(_SETTING):
        from .startup_profile import seed_icon_preferences
        seed_icon_preferences(settings)
    host._arquitectura_toolbar_state_guard = guard
    host.installEventFilter(guard)
    app = QApplication.instance()
    if app is not None:
        app.aboutToQuit.connect(guard.save)
    QTimer.singleShot(0, guard.restore)
