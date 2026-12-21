# SPDX-License-Identifier: GPL-3.0-or-later
"""A single on-demand Qt worker; only QImage is created off the GUI thread."""
from PySide6.QtCore import QObject, QRunnable, Signal
from threading import Event
from .preview import render_file, PreviewCancelled


class ThumbnailSignals(QObject):
    done = Signal(int, object, object, str, bool)


class ThumbnailJob(QRunnable):
    def __init__(self, epoch, path):
        super().__init__()
        self.epoch, self.path = epoch, path
        self.signals = ThumbnailSignals()
        self.cancelled = Event()

    def run(self):
        image, error = None, ''
        # IngeCAD's rule for every worker thread: Python's garbage collector
        # must not run here, or it can destroy Qt objects of the GUI thread.
        try:
            from core.gc_guard import paused
        except ImportError:
            from contextlib import nullcontext as paused
        with paused():
            try:
                image = render_file(self.path, (276, 196), self.cancelled.is_set)
            except PreviewCancelled:
                pass
            except Exception as exc:
                error = str(exc) or type(exc).__name__
        self.signals.done.emit(self.epoch, self.path, image, error, self.cancelled.is_set())
