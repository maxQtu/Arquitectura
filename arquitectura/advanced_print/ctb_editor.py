from __future__ import annotations
from ..textos import _t

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QColorDialog,
)


LINEWEIGHTS = [
    0.0, 0.05, 0.09, 0.10, 0.13, 0.15, 0.18, 0.20, 0.25, 0.30,
    0.35, 0.40, 0.45, 0.50, 0.53, 0.60, 0.65, 0.70, 0.80, 0.90,
    1.00, 1.06, 1.20, 1.40, 1.58, 2.00, 2.11,
]


def _aci_rgb(aci: int) -> tuple[int, int, int]:
    try:
        from ezdxf.colors import aci2rgb
        rgb = aci2rgb(aci)
        return int(rgb.r), int(rgb.g), int(rgb.b)
    except Exception:
        fallback = {
            1: (255, 0, 0), 2: (255, 255, 0), 3: (0, 255, 0),
            4: (0, 255, 255), 5: (0, 0, 255), 6: (255, 0, 255),
            7: (255, 255, 255),
        }
        return fallback.get(aci, (180, 180, 180))


class CtbEditorDialog(QDialog):
    """Small CTB editor focused on the properties IngeCAD currently plots."""

    def __init__(self, parent, ctb_name: str = ""):
        super().__init__(parent)
        self.ctb_name = ctb_name or "acad.ctb"
        self.path: Path | None = None
        self.table_data = None
        self.setWindowTitle(_t('Editar CTB - {a0}', a0=self.ctb_name))
        self.resize(790, 720)
        self.setMinimumSize(690, 520)
        self._build_ui()
        self._load()

    def _build_ui(self):
        root = QVBoxLayout(self)
        intro = QLabel(
            _t("Edite cómo se imprimen los colores ACI. Los cambios afectan al CTB, no al dibujo.")
        )
        intro.setWordWrap(True)
        root.addWidget(intro)

        self.grid = QTableWidget(255, 5)
        self.grid.setHorizontalHeaderLabels([
            _t("Color dibujo"), _t("Muestra"), _t("Color a imprimir"), _t("Grosor"), _t("Tramado"),
        ])
        self.grid.verticalHeader().setVisible(False)
        self.grid.setAlternatingRowColors(True)
        self.grid.setSelectionBehavior(QTableWidget.SelectRows)
        self.grid.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.grid.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.grid.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.grid.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.grid.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        root.addWidget(self.grid, 1)

        actions = QHBoxLayout()
        self.status = QLabel("")
        actions.addWidget(self.status, 1)
        self.btn_save = QPushButton(_t("Guardar"))
        self.btn_save_as = QPushButton(_t("Guardar como…"))
        self.btn_close = QPushButton(_t("Cerrar"))
        actions.addWidget(self.btn_save)
        actions.addWidget(self.btn_save_as)
        actions.addWidget(self.btn_close)
        root.addLayout(actions)

        self.btn_save.clicked.connect(self._save)
        self.btn_save_as.clicked.connect(self._save_as)
        self.btn_close.clicked.connect(self.accept)

    def _load(self):
        try:
            from core import plotstyles
            from ezdxf.addons import acadctb

            self.path = plotstyles.resolve(self.ctb_name)
            if self.path is None:
                # If the selected entry is empty or missing, start from acad.ctb.
                self.path = plotstyles.resolve("acad.ctb")
            if self.path is not None:
                table = acadctb.load(str(self.path))
                if self.path.suffix.lower() != ".ctb":
                    raise ValueError("El editor solo admite tablas CTB, no STB.")
            else:
                table = acadctb.new_ctb()
            self.table_data = table
            self._fill_rows()
            self.status.setText(str(self.path) if self.path else _t("CTB nuevo"))
        except Exception as exc:
            QMessageBox.critical(self, _t("Editar CTB"), _t('No se pudo abrir la tabla CTB.\n\n{a0}: {a1}', a0=type(exc).__name__, a1=exc))
            self.reject()

    def _fill_rows(self):
        table = self.table_data
        if table is None:
            return
        self.grid.setUpdatesEnabled(False)
        try:
            for row, aci in enumerate(range(1, 256)):
                rgb = _aci_rgb(aci)
                item = QTableWidgetItem(str(aci))
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                item.setTextAlignment(Qt.AlignCenter)
                self.grid.setItem(row, 0, item)

                swatch = QTableWidgetItem("")
                swatch.setFlags(swatch.flags() & ~Qt.ItemIsEditable)
                swatch.setBackground(QColor(*rgb))
                swatch.setToolTip(_t('ACI {a0}: RGB {a1}, {a2}, {a3}', a0=aci, a1=rgb[0], a2=rgb[1], a3=rgb[2]))
                self.grid.setItem(row, 1, swatch)

                style = table[aci]
                out = QComboBox()
                out.addItem(_t("Color de objeto"), "object")
                out.addItem(_t("Negro"), "black")
                out.addItem(_t("Escala de grises"), "gray")
                out.addItem(_t("Personalizado…"), "custom")
                out.addItem(_t("No imprimir"), "none")
                mode = "object"
                custom = None
                if int(getattr(style, "screen", 100)) == 0:
                    mode = "none"
                elif bool(getattr(style, "grayscale", False)):
                    mode = "gray"
                elif style.has_object_color():
                    mode = "object"
                elif style.color == (0, 0, 0):
                    mode = "black"
                else:
                    mode = "custom"
                    custom = tuple(style.color) if style.color else rgb
                out.setCurrentIndex(max(0, out.findData(mode)))
                out.setProperty("custom_rgb", custom)
                out.currentIndexChanged.connect(lambda _idx, combo=out: self._output_changed(combo))
                self.grid.setCellWidget(row, 2, out)

                weight = QComboBox()
                weight.addItem(_t("Objeto"), 0.0)
                for mm in LINEWEIGHTS[1:]:
                    weight.addItem(f"{mm:.2f} mm", mm)
                try:
                    current = float(style.get_lineweight())
                except Exception:
                    current = 0.0
                best = min(range(weight.count()), key=lambda i: abs(float(weight.itemData(i)) - current))
                weight.setCurrentIndex(best)
                self.grid.setCellWidget(row, 3, weight)

                screen = QSpinBox()
                screen.setRange(0, 100)
                screen.setSuffix(" %")
                screen.setValue(int(getattr(style, "screen", 100)))
                self.grid.setCellWidget(row, 4, screen)
                self.grid.setRowHeight(row, 25)
        finally:
            self.grid.setUpdatesEnabled(True)

    def _output_changed(self, combo: QComboBox):
        if combo.currentData() != "custom":
            return
        old = combo.property("custom_rgb") or (0, 0, 0)
        chosen = QColorDialog.getColor(QColor(*old), self, "Color de impresión")
        if chosen.isValid():
            combo.setProperty("custom_rgb", (chosen.red(), chosen.green(), chosen.blue()))
            combo.setToolTip(_t('RGB {a0}, {a1}, {a2}', a0=chosen.red(), a1=chosen.green(), a2=chosen.blue()))
        elif combo.property("custom_rgb") is None:
            combo.setCurrentIndex(combo.findData("object"))

    def _apply_widgets(self):
        table = self.table_data
        if table is None:
            return
        for row, aci in enumerate(range(1, 256)):
            style = table[aci]
            out = self.grid.cellWidget(row, 2)
            weight = self.grid.cellWidget(row, 3)
            screen = self.grid.cellWidget(row, 4)
            mode = out.currentData()

            # Reset color policy bits we expose, then apply selected output.
            style.grayscale = False
            style.dithering = True
            if mode == "black":
                style.color = (0, 0, 0)
            elif mode == "gray":
                style.set_object_color()
                style.grayscale = True
            elif mode == "custom":
                rgb = out.property("custom_rgb") or _aci_rgb(aci)
                style.color = tuple(rgb)
            else:
                style.set_object_color()

            if mode == "none":
                style.screen = 0
            else:
                style.screen = int(screen.value())
                if style.screen <= 0:
                    style.screen = 100

            style.set_lineweight(float(weight.currentData()))

    def _write_to(self, target: Path) -> bool:
        try:
            from core import plotstyles
            self._apply_widgets()
            target.parent.mkdir(parents=True, exist_ok=True)
            plotstyles._save(self.table_data, target)
            self.path = target
            self.ctb_name = target.name
            self.setWindowTitle(_t('Editar CTB - {a0}', a0=self.ctb_name))
            self.status.setText(str(target))
            return True
        except Exception as exc:
            QMessageBox.critical(self, _t("Editar CTB"), _t('No se pudo guardar la tabla CTB.\n\n{a0}: {a1}', a0=type(exc).__name__, a1=exc))
            return False

    def _save(self):
        if self.path is None:
            self._save_as()
            return
        if self._write_to(self.path):
            QMessageBox.information(self, _t("Editar CTB"), _t('Tabla guardada: {a0}', a0=self.path.name))

    def _save_as(self):
        try:
            from core import plotstyles
            start = plotstyles.folder() / self.ctb_name
        except Exception:
            start = Path.home() / self.ctb_name
        filename, _ = QFileDialog.getSaveFileName(self, _t("Guardar tabla CTB"), str(start), "Tabla CTB (*.ctb)")
        if not filename:
            return
        target = Path(filename)
        if target.suffix.lower() != ".ctb":
            target = target.with_suffix(".ctb")
        if self._write_to(target):
            QMessageBox.information(self, _t("Editar CTB"), _t('Tabla guardada: {a0}', a0=target.name))
