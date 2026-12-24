# SPDX-License-Identifier: GPL-3.0-or-later
"""Small, modal measurement result dialog shared by measurement commands.

The Qt imports are deliberately delayed until a result is available, so that
loading the Arquitectura plugin does not require creating a Qt widget.
"""
from __future__ import annotations
from .textos import _t


def show_measurement_result(ctx, message: str) -> None:
    """Display a centered information box with an explicit Aceptar button.

    The caller has already echoed the measurement, so the result remains
    available in the command history even if a GUI is unavailable.
    """
    from PySide6.QtWidgets import QMessageBox, QWidget

    owner = getattr(getattr(ctx, "services", None), "window", None)
    if not isinstance(owner, QWidget):
        owner = getattr(ctx, "host", None)
        if not isinstance(owner, QWidget):
            owner = None

    dialog = QMessageBox(owner)
    # Results are informational, but the blue exclamation icon consumes
    # space that is better used by the actual measurement.
    dialog.setIcon(QMessageBox.NoIcon)
    dialog.setWindowTitle(_t("Mensaje de IngeCAD"))
    dialog.setText(_t(message))
    dialog.setStyleSheet("""
        QMessageBox { background-color: palette(window); }
        QMessageBox QLabel {
            font-size: 16px;
            font-weight: 600;
            padding: 12px 16px;
            min-width: 260px;
        }
        QMessageBox QPushButton {
            font-size: 13px;
            min-width: 92px;
            min-height: 30px;
            padding: 5px 14px;
        }
    """)
    dialog.setStandardButtons(QMessageBox.Ok)
    dialog.button(QMessageBox.Ok).setText(_t("Aceptar"))
    dialog.setModal(True)
    dialog.exec()


def show_measure_sum_dialog(ctx, on_finish):
    """Open a modeless, owned palette; return None for a headless context.

    Only the measuring tool owns the numbers. The palette never runs a nested
    event loop and never invokes a drawing command itself.
    """
    try:
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout,
                                       QLabel, QListWidget, QPushButton,
                                       QVBoxLayout, QWidget)
    except ImportError:
        return None
    if not isinstance(QApplication.instance(), QApplication):
        return None
    owner = getattr(getattr(ctx, "services", None), "window", None)
    if not isinstance(owner, QWidget):
        owner = getattr(ctx, "host", None)
    if not isinstance(owner, QWidget):
        return None

    # A finished result may still be visible. Reuse its screen position and
    # close it before starting a fresh sum; never stack old palettes.
    previous = getattr(owner, "_arch_measure_sum_dialog", None)
    position = None
    if previous is not None:
        try:
            position = previous.pos()
            previous.close()
        except RuntimeError:  # Qt already disposed of the previous widget
            pass

    class MeasureSumDialog(QDialog):
        def __init__(self):
            super().__init__(owner, Qt.Tool | Qt.WindowCloseButtonHint)
            self._on_finish = on_finish
            self._entries = ()
            self._total_text = ""
            self._finished = False
            self._closing = False
            self.setWindowTitle(_t("Medidas acumuladas"))
            self.setModal(False)
            self.setWindowModality(Qt.NonModal)
            self.setAttribute(Qt.WA_ShowWithoutActivating, True)
            self.setAttribute(Qt.WA_DeleteOnClose, True)
            self.resize(310, 300)
            self.setMinimumSize(255, 220)
            self.setStyleSheet("""
                QDialog { background-color: palette(window); }
                QLabel#measureTotal { font-size: 19px; font-weight: 600; }
                QLabel#measureCount { font-size: 13px; }
                QListWidget { font-size: 14px; }
                QPushButton { font-size: 13px; min-height: 28px;
                              padding: 3px 10px; }
            """)
            layout = QVBoxLayout(self)
            layout.setContentsMargins(12, 12, 12, 12)
            layout.setSpacing(7)
            self._status = QLabel(self)
            self._status.setWordWrap(True)
            layout.addWidget(self._status)
            self._list = QListWidget(self)
            self._list.setAlternatingRowColors(True)
            self._list.setFocusPolicy(Qt.NoFocus)
            layout.addWidget(self._list, 1)
            self._count = QLabel(self)
            self._count.setObjectName("measureCount")
            layout.addWidget(self._count)
            self._total = QLabel(self)
            self._total.setObjectName("measureTotal")
            self._total.setWordWrap(True)
            layout.addWidget(self._total)
            buttons = QHBoxLayout()
            self._copy = QPushButton(_t("Copiar"), self)
            self._done = QPushButton(_t("Terminar"), self)
            for button in (self._copy, self._done):
                button.setAutoDefault(False)
                button.setDefault(False)
                button.setFocusPolicy(Qt.NoFocus)
                buttons.addWidget(button)
            self._copy.clicked.connect(self._copy_results)
            self._done.clicked.connect(self._finish_or_close)
            layout.addLayout(buttons)

        def update_results(self, entries, total, pending=False):
            """Update only the changed tail, including Undo and Reset."""
            entries = tuple(entries)
            prefix = 0
            for old, new in zip(self._entries, entries):
                if old != new:
                    break
                prefix += 1
            if entries != self._entries:
                while self._list.count() > prefix:
                    self._list.takeItem(self._list.count() - 1)
                for index in range(prefix, len(entries)):
                    self._list.addItem(f"{index + 1}.   {entries[index]}")
                self._list.scrollToBottom()
            self._entries = entries
            self._total_text = f"Total = {total}"
            self._count.setText(_t('Medidas: {a0}', a0=len(entries)))
            self._total.setText(self._total_text)
            self._status.setText(_t("Medición finalizada.") if self._finished else
                                 (_t("Selecciona el segundo punto.") if pending else
                                  _t("Selecciona el primer punto.")))

        def finish_results(self):
            """Keep the final total visible without retaining the active tool."""
            self._on_finish = None
            self._finished = True
            self._done.setText(_t("Cerrar"))
            self._status.setText(_t("Medición finalizada."))

        def _copy_results(self):
            text = "\n".join([*(f"{i + 1}. {entry}" for i, entry in
                                 enumerate(self._entries)), self._total_text])
            QApplication.clipboard().setText(_t(text))
            if not self._finished:
                # A button click can activate a floating tool window. Return
                # to the drawing so measuring (including typed input) resumes.
                owner.activateWindow()
                viewport = getattr(owner, "viewport", None)
                if isinstance(viewport, QWidget):
                    viewport.setFocus()

        def _finish_or_close(self):
            callback = self._on_finish
            if callback is None:
                self.close()
            else:
                callback()
                owner.activateWindow()
                viewport = getattr(owner, "viewport", None)
                if isinstance(viewport, QWidget):
                    viewport.setFocus()

        def dismiss(self):
            # Tool-driven cancellation must not recursively finish the tool.
            self._on_finish = None
            if not self._closing:
                self.close()

        def reject(self):
            # Escape in the palette follows the same path as its close box.
            self.close()

        def closeEvent(self, event):
            self._closing = True
            callback, self._on_finish = self._on_finish, None
            if getattr(owner, "_arch_measure_sum_dialog", None) is self:
                owner._arch_measure_sum_dialog = None
            event.accept()
            if callback is not None:
                callback(close_dialog=True)

    dialog = MeasureSumDialog()
    owner._arch_measure_sum_dialog = dialog
    # Position near the upper-right corner rather than over the centre of
    # the drawing. If a previous result is still open, reuse its position.
    if position is None:
        position = owner.mapToGlobal(QPoint(max(0, owner.width() - dialog.width() - 24), 90))
    screen = owner.screen()
    if screen is not None:
        area = screen.availableGeometry()
        position = QPoint(max(area.left(), min(position.x(), area.right() - dialog.width())),
                          max(area.top(), min(position.y(), area.bottom() - dialog.height())))
    dialog.move(position)
    dialog.show()  # deliberately NOT exec(), open(), or a modal message box
    return dialog
