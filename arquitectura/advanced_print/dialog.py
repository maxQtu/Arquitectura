from __future__ import annotations
from ..textos import _t

import hashlib
import json
import os
import tempfile
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtPrintSupport import QPrintDialog, QPrintPreviewDialog, QPrinter
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from formats import pdf_out


EXTRA_PAPER_SIZES_MM = {
    "A1a": (630.0, 594.0),
    "A1b": (1050.0, 594.0),
    "A1c": (1260.0, 594.0),
}

PROFILE_KEY = "plugins/imprimir/profiles"
LAST_PROFILE_KEY = "plugins/imprimir/last_profile"
LAST_STATE_KEY = "plugins/imprimir/last_state"
WINDOW_STATE_PREFIX = "plugins/imprimir/window/"
DEFAULT_PROFILE = "SITO"
PICK_WINDOW = 2


def _ensure_plot_backend_compat():
    """Repair the IngeCAD PDF backend used by current builds.

    TolerantFrontend expects every backend to expose ``_open`` so it can
    unwind nested entities after a rendering error.  The plotting backend in
    some IngeCAD builds tracks the same nesting in ``_entering`` instead.
    Patch the backend constructor once so every newly-created plot backend has
    ``_open`` as an alias of that list.
    """
    cls = pdf_out._plot_backend_class()
    if getattr(cls, "_imprimir_open_compat", False):
        return
    original_init = cls.__init__

    def compat_init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        if not hasattr(self, "_open"):
            self._open = self._entering

    cls.__init__ = compat_init
    cls._imprimir_open_compat = True


# The XREF CTB plot hook is Qt-independent so it can be regression tested
# with real DXFs without launching a print dialog.
from .xref_ctb import install_xref_ctb_patch as _install_xref_ctb_patch

class AdvancedPrintDialog(QDialog):
    """Advanced print front-end that uses IngeCAD's existing plotting engine."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.document = window.document
        self.layout_name = getattr(window, "_active_layout", "Model")
        self._window_rect = None
        self._custom_paper_mm = (420.0, 297.0)
        self.settings = QSettings()
        self.setWindowTitle(_t("Imprimir"))
        self.resize(930, 590)
        self.setMinimumSize(860, 540)
        self._build_ui()
        self._load_profiles()
        self._connect_signals()
        self._restore_last_profile()
        self._restore_last_state()
        self._update_state()

    # ---------- UI ----------
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        # Profile controls are intentionally kept off-screen for backwards
        # compatibility with previously saved settings.  The visible profile
        # strip (Ajustes Archivo / SITO / Guardar / Eliminar / Cargar) was
        # removed to simplify the print dialog; normal working settings still
        # persist automatically through LAST_STATE_KEY.
        self.rb_file = QRadioButton()
        self.rb_system = QRadioButton()
        self.rb_file.setChecked(True)
        self.profile = QComboBox()
        self.profile.setEditable(True)
        self.btn_save_profile = QPushButton()
        self.btn_delete_profile = QPushButton()
        self.btn_load_profile = QPushButton()
        for _w in (self.rb_file, self.rb_system, self.profile,
                   self.btn_save_profile, self.btn_delete_profile,
                   self.btn_load_profile):
            _w.hide()

        top = QHBoxLayout()
        root.addLayout(top, 1)

        left = QVBoxLayout()
        right = QVBoxLayout()
        top.addLayout(left, 2)
        top.addLayout(right, 1)

        # Device / image
        device = QGroupBox(_t("Dispositivo/Imagen"))
        dl = QVBoxLayout(device)
        drow = QHBoxLayout()
        self.rb_printer = QRadioButton(_t("Impresora/Plotter"))
        self.rb_image = QRadioButton(_t("Imagen"))
        self.rb_printer.setChecked(True)
        self.device_combo = QComboBox()
        self.device_combo.addItems(["PDF de IngeCAD", "Impresora del sistema"])
        drow.addWidget(self.rb_printer)
        drow.addWidget(self.rb_image)
        drow.addWidget(self.device_combo, 1)
        dl.addLayout(drow)
        self.summary = QLabel()
        self.summary.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.summary.setWordWrap(True)
        self.summary.setMinimumHeight(155)
        self.summary.setStyleSheet("QLabel { border: 1px solid palette(mid); padding: 8px; background: palette(base); }")
        dl.addWidget(self.summary)
        left.addWidget(device)

        # Area + reference + scale
        bottom_row = QHBoxLayout()
        left.addLayout(bottom_row)

        area_box = QGroupBox(_t("Área Plot"))
        af = QFormLayout(area_box)
        self.area = QComboBox()
        if self.layout_name != "Model":
            self.area.addItem(_t("Presentación / Layout"), "layout")
        self.area.addItem(_t("Extensiones"), "extents")
        self.area.addItem(_t("Vista actual"), "view")
        self.area.addItem(_t("Por Ventana"), "window")
        self.btn_window = QPushButton(_t("Seleccionar ventana ↗"))
        af.addRow(self.area)
        af.addRow(self.btn_window)
        bottom_row.addWidget(area_box)

        ref_box = QGroupBox(_t("Punto de referencia"))
        rf = QFormLayout(ref_box)
        self.reference = QComboBox()
        self.reference.addItems(["Medio", "Inferior izquierda", "Superior izquierda", "Inferior derecha", "Superior derecha"])
        rf.addRow(self.reference)
        bottom_row.addWidget(ref_box)

        scale_box = QGroupBox(_t("Escala"))
        sg = QGridLayout(scale_box)
        self.fit = QRadioButton(_t("Ajustar a papel"))
        self.fixed = QRadioButton(_t("Escala"))
        self.fixed.setChecked(True)
        self.scale = QComboBox()
        self.scale.addItems(["1:1", "1:5", "1:10", "1:20", "1:25", "1:30", "1:50", "1:75", "1:100", "1:200", "1:250", "1:300", "1:500", "1:1000", "1:2000", "Personal"])
        self.drawing_units = QComboBox()
        self.drawing_units.addItem(_t("Milímetros"), 1.0)
        self.drawing_units.addItem(_t("Centímetros"), 10.0)
        self.drawing_units.addItem(_t("Metros"), 1000.0)
        self.drawing_units.addItem(_t("Pulgadas"), 25.4)
        self.drawing_units.addItem(_t("Pies"), 304.8)
        detected_mm = self._detected_drawing_unit_mm()
        unit_idx = self.drawing_units.findData(detected_mm)
        self.drawing_units.setCurrentIndex(unit_idx if unit_idx >= 0 else 2)
        self.scale.setCurrentText("1:50")
        self.custom_scale = QDoubleSpinBox()
        self.custom_scale.setRange(0.000001, 1_000_000_000)
        self.custom_scale.setDecimals(6)
        self.custom_scale.setValue(50.0)
        self.custom_scale.setSuffix(" : 1")
        self.custom_scale.setVisible(False)
        sg.addWidget(self.fit, 0, 0)
        sg.addWidget(self.fixed, 0, 1)
        sg.addWidget(self.scale, 0, 2)
        sg.addWidget(self.custom_scale, 1, 2)
        sg.addWidget(QLabel(_t("Unidad dibujo")), 2, 0, 1, 2)
        sg.addWidget(self.drawing_units, 2, 2)
        bottom_row.addWidget(scale_box, 2)

        # Vector mode
        vector = QGroupBox(_t("Modo Color Vector"))
        vf = QFormLayout(vector)
        self.vector_style = QComboBox()
        self.vector_style.addItems(["Tabla Color", "Color", "Monocromo", "Escala grises"])
        self.ctb = QComboBox()
        self.ctb.addItem(_t("Ninguno"), "")
        try:
            from core import plotstyles
            for name in plotstyles.available():
                self.ctb.addItem(name, name)
        except Exception:
            pass
        self.lineweights = QCheckBox(_t("Color y Grosor"))
        self.lineweights.setChecked(True)
        self.linetype_scale = QCheckBox(_t("Escala Tipo Línea"))
        self.linetype_scale.setChecked(True)
        vf.addRow(_t("Estilo"), self.vector_style)
        ctb_row = QHBoxLayout()
        ctb_row.addWidget(self.ctb, 1)
        self.btn_edit_ctb = QPushButton(_t("Editar…"))
        self.btn_edit_ctb.setToolTip(_t("Editar colores y grosores de la tabla CTB seleccionada"))
        ctb_row.addWidget(self.btn_edit_ctb)
        ctb_wrap = QWidget()
        ctb_wrap.setLayout(ctb_row)
        vf.addRow(_t("Tabla CTB"), ctb_wrap)
        vf.addRow(self.lineweights)
        vf.addRow(self.linetype_scale)
        right.addWidget(vector)

        # Raster/fill/text
        modes = QGroupBox(_t("Modos de salida"))
        mf = QFormLayout(modes)
        self.raster_mode = QComboBox(); self.raster_mode.addItems(["Color", "Escala grises", "Monocromo"])
        self.fill_mode = QComboBox(); self.fill_mode.addItems(["Color", "Escala grises", "Monocromo"])
        self.text_mode = QComboBox(); self.text_mode.addItems(["Tabla Color", "Color", "Monocromo"])
        mf.addRow(_t("Modo Raster"), self.raster_mode)
        mf.addRow(_t("Modo Relleno"), self.fill_mode)
        mf.addRow(_t("Modo Texto"), self.text_mode)
        right.addWidget(modes)

        # Paper
        paper_box = QGroupBox(_t("Papel"))
        pf = QGridLayout(paper_box)
        self.paper = QComboBox()
        base_papers = [str(p) for p in pdf_out.PAPER_SIZES_MM if str(p).strip().lower() != "letter"]
        insert_after = "A1" if "A1" in base_papers else None
        for p in base_papers:
            self.paper.addItem(p)
            if p == insert_after:
                for extra_name in ("A1a", "A1b", "A1c"):
                    self.paper.addItem(extra_name)
        if insert_after is None:
            for extra_name in ("A1a", "A1b", "A1c"):
                self.paper.addItem(extra_name)
        self.paper.setCurrentText("A3" if self.paper.findText("A3") >= 0 else self.paper.currentText())
        self.btn_custom_paper = QPushButton(_t("Personalizado…"))
        self.landscape = QCheckBox(_t("Apaisado"))
        self.landscape.setChecked(True)
        self.dpi = QComboBox()
        for _dpi in (144, 300, 600, 1200, 2400, 3600, 4000):
            self.dpi.addItem(_t('{a0} ppp', a0=_dpi), _dpi)
        self.dpi.setCurrentIndex(self.dpi.findData(1200))
        pf.addWidget(QLabel(_t("Formato")), 0, 0); pf.addWidget(self.paper, 0, 1)
        pf.addWidget(self.btn_custom_paper, 0, 2)
        pf.addWidget(self.landscape, 1, 1)
        pf.addWidget(QLabel(_t("Resolución")), 2, 0); pf.addWidget(self.dpi, 2, 1)
        right.addWidget(paper_box)
        right.addStretch(1)

        # Footer info and buttons
        info = QGroupBox(_t("Área a Imprimir"))
        il = QGridLayout(info)
        self.info_drawing = QLabel(_t("Dibujo: —"))
        self.info_paper = QLabel(_t("Papel Neto: —"))
        self.info_output = QLabel(_t("Dibujo a imprimir: —"))
        il.addWidget(self.info_drawing, 0, 0)
        il.addWidget(self.info_paper, 1, 0)
        il.addWidget(self.info_output, 2, 0)
        root.addWidget(info)

        btns = QHBoxLayout()
        btns.addStretch(1)
        self.btn_preview = QPushButton(_t("Vista Previa"))
        self.btn_pdf = QPushButton(_t("Guardar PDF"))
        self.btn_frames = QPushButton(_t("Publicar marcos a PDF"))
        self.btn_print = QPushButton(_t("Imprimir"))
        self.btn_close = QPushButton(_t("Cerrar"))
        btns.addWidget(self.btn_preview)
        btns.addWidget(self.btn_pdf)
        btns.addWidget(self.btn_frames)
        btns.addWidget(self.btn_print)
        btns.addWidget(self.btn_close)
        root.addLayout(btns)

    def _connect_signals(self):
        widgets = [self.area, self.reference, self.scale, self.custom_scale, self.drawing_units, self.paper,
                   self.landscape, self.dpi, self.vector_style, self.ctb, self.lineweights,
                   self.raster_mode, self.fill_mode, self.text_mode]
        for w in widgets:
            sig = getattr(w, "currentIndexChanged", None) or getattr(w, "valueChanged", None) or getattr(w, "toggled", None)
            if sig:
                sig.connect(self._update_state)
        self.fit.toggled.connect(self._update_state)
        self.fixed.toggled.connect(self._update_state)
        self.scale.currentTextChanged.connect(self._scale_changed)
        # Selecting a concrete scale is an explicit request to leave Fit mode.
        # Use activated (user action only), so restoring a saved Fit profile is not altered.
        self.scale.activated.connect(lambda _i: self.fixed.setChecked(True))
        self.btn_save_profile.clicked.connect(self._save_profile)
        self.btn_load_profile.clicked.connect(self._load_selected_profile)
        self.btn_delete_profile.clicked.connect(self._delete_profile)
        self.profile.currentTextChanged.connect(lambda _t: None)
        self.btn_window.clicked.connect(self._pick_window)
        self.btn_edit_ctb.clicked.connect(self._edit_ctb)
        self.btn_custom_paper.clicked.connect(self._edit_custom_paper)
        self.btn_preview.clicked.connect(self._preview)
        self.btn_pdf.clicked.connect(self._save_pdf)
        self.btn_frames.clicked.connect(self._publish_frames)
        self.btn_print.clicked.connect(self._print)
        self.btn_close.clicked.connect(self.reject)

    def _refresh_ctb_combo(self, select_name: str = ""):
        current = select_name or (self.ctb.currentData() or "")
        self.ctb.blockSignals(True)
        self.ctb.clear()
        self.ctb.addItem(_t("Ninguno"), "")
        try:
            from core import plotstyles
            for name in plotstyles.available():
                self.ctb.addItem(name, name)
        except Exception:
            pass
        idx = self.ctb.findData(current)
        self.ctb.setCurrentIndex(idx if idx >= 0 else 0)
        self.ctb.blockSignals(False)
        self._update_state()

    def _edit_ctb(self):
        name = self.ctb.currentData() or "acad.ctb"
        try:
            from .ctb_editor import CtbEditorDialog
            dlg = CtbEditorDialog(self, name)
            dlg.exec()
            # Refresh immediately so Save As appears in the print dialog.
            self._refresh_ctb_combo(getattr(dlg, "ctb_name", name))
        except Exception as exc:
            QMessageBox.critical(self, _t("Editar CTB"), _t('No se pudo abrir el editor CTB.\n\n{a0}: {a1}', a0=type(exc).__name__, a1=exc))

    def _edit_custom_paper(self):
        dlg = QDialog(self)
        dlg.setWindowTitle(_t("Formato personalizado"))
        layout = QFormLayout(dlg)
        width = QDoubleSpinBox()
        height = QDoubleSpinBox()
        for spin in (width, height):
            spin.setRange(10.0, 5000.0)
            spin.setDecimals(1)
            spin.setSingleStep(1.0)
            spin.setSuffix(" mm")
        width.setValue(float(self._custom_paper_mm[0]))
        height.setValue(float(self._custom_paper_mm[1]))
        layout.addRow(_t("Ancho"), width)
        layout.addRow(_t("Alto"), height)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        layout.addRow(buttons)
        if dlg.exec() != QDialog.Accepted:
            return
        self._custom_paper_mm = (float(width.value()), float(height.value()))
        if self.paper.findText("Personalizado") < 0:
            self.paper.addItem("Personalizado")
        self.paper.setCurrentText("Personalizado")
        self._persist_last_state()
        self._update_state()

    def _paper_dimensions_mm(self):
        paper_name = self.paper.currentText()
        if paper_name == "Personalizado":
            w, h = self._custom_paper_mm
        elif paper_name in EXTRA_PAPER_SIZES_MM:
            w, h = EXTRA_PAPER_SIZES_MM[paper_name]
        else:
            w, h = pdf_out.PAPER_SIZES_MM.get(paper_name, (210.0, 297.0))
        w, h = float(w), float(h)
        if self.landscape.isChecked() and h > w:
            w, h = h, w
        elif not self.landscape.isChecked() and w > h:
            w, h = h, w
        return w, h

    # ---------- profiles ----------
    def _load_profiles(self):
        raw = self.settings.value(PROFILE_KEY, "")
        try:
            self.profiles = json.loads(raw) if raw else {}
        except Exception:
            self.profiles = {}
        if DEFAULT_PROFILE not in self.profiles:
            self.profiles[DEFAULT_PROFILE] = self._state_dict()
        self._refresh_profile_combo()

    def _refresh_profile_combo(self):
        current = self.profile.currentText().strip()
        self.profile.blockSignals(True)
        self.profile.clear()
        for name in sorted(self.profiles):
            self.profile.addItem(name)
        if current:
            self.profile.setEditText(current)
        self.profile.blockSignals(False)

    def _restore_last_profile(self):
        name = str(self.settings.value(LAST_PROFILE_KEY, DEFAULT_PROFILE))
        if name in self.profiles:
            self.profile.setCurrentText(name)
            self._apply_state(self.profiles[name])


    def _document_window_key(self):
        """Stable QSettings key for the current drawing's plot window."""
        try:
            path = getattr(self.document, "path", None)
            if path:
                identity = os.path.normcase(os.path.abspath(str(path)))
            else:
                # Unsaved drawings cannot be restored across application runs
                # reliably.  Keep them isolated from saved drawings anyway.
                identity = f"unsaved:{id(self.document)}"
            digest = hashlib.sha1(identity.encode("utf-8", "replace")).hexdigest()
            return WINDOW_STATE_PREFIX + digest
        except Exception:
            return None

    def _load_window_rect(self):
        key = self._document_window_key()
        if not key:
            return None
        raw = self.settings.value(key, "")
        if not raw:
            return None
        try:
            rect = json.loads(raw)
            if isinstance(rect, (list, tuple)) and len(rect) == 4:
                return [float(v) for v in rect]
        except Exception:
            pass
        return None

    def _save_window_rect(self):
        key = self._document_window_key()
        if not key or self._window_rect is None:
            return
        try:
            rect = self._window_rect
            if not isinstance(rect, (list, tuple)):
                rect = [rect.left(), rect.bottom(), rect.right(), rect.top()]
            rect = [float(v) for v in rect]
            self.settings.setValue(key, json.dumps(rect))
        except Exception:
            pass

    def _restore_last_state(self):
        """Restore the last controls and this drawing's last plot window."""
        raw = self.settings.value(LAST_STATE_KEY, "")
        if not raw:
            state = {}
        else:
            try:
                state = json.loads(raw)
            except Exception:
                state = {}
        # The general UI state is global, but the picked rectangle belongs to
        # a specific drawing and is stored separately by drawing path.
        state["window"] = self._load_window_rect()
        self._apply_state(state)

    def _persist_last_state(self):
        state = self._state_dict()
        # Never place drawing coordinates in the global state; save them under
        # a key derived from the current DWG/DXF path instead.
        state["window"] = None
        try:
            self._save_window_rect()
            self.settings.setValue(LAST_STATE_KEY, json.dumps(state))
            self.settings.setValue(LAST_PROFILE_KEY, self.profile.currentText().strip() or DEFAULT_PROFILE)
            self.settings.sync()
        except Exception:
            pass

    def reject(self):
        self._persist_last_state()
        super().reject()

    def closeEvent(self, event):
        self._persist_last_state()
        super().closeEvent(event)

    def _save_profile(self):
        name = self.profile.currentText().strip() or DEFAULT_PROFILE
        self.profiles[name] = self._state_dict()
        self.settings.setValue(PROFILE_KEY, json.dumps(self.profiles))
        self.settings.setValue(LAST_PROFILE_KEY, name)
        self._refresh_profile_combo()
        self.profile.setCurrentText(name)
        self.window.command_line.echo(_t('Perfil de impresión guardado: {a0}', a0=name))

    def _load_selected_profile(self):
        name = self.profile.currentText().strip()
        state = self.profiles.get(name)
        if state is None:
            QMessageBox.information(self, _t("Imprimir"), _t("No existe el perfil '{a0}'.", a0=name))
            return
        self._apply_state(state)
        self.settings.setValue(LAST_PROFILE_KEY, name)

    def _delete_profile(self):
        name = self.profile.currentText().strip()
        if name == DEFAULT_PROFILE:
            QMessageBox.information(self, _t("Imprimir"), _t("El perfil SITO se conserva como perfil base."))
            return
        if name in self.profiles:
            del self.profiles[name]
            self.settings.setValue(PROFILE_KEY, json.dumps(self.profiles))
            self._refresh_profile_combo()
            self.profile.setCurrentText(DEFAULT_PROFILE)
            self._apply_state(self.profiles[DEFAULT_PROFILE])

    def _state_dict(self):
        return {
            "area": self.area.currentData() if hasattr(self, "area") else "extents",
            "reference": self.reference.currentText() if hasattr(self, "reference") else "Medio",
            "fit": self.fit.isChecked() if hasattr(self, "fit") else False,
            "scale": self.scale.currentText() if hasattr(self, "scale") else "1:50",
            "custom_scale": self.custom_scale.value() if hasattr(self, "custom_scale") else 50.0,
            "drawing_unit_mm": self.drawing_units.currentData() if hasattr(self, "drawing_units") else 1000.0,
            "paper": self.paper.currentText() if hasattr(self, "paper") else "A3",
            "custom_paper_mm": list(self._custom_paper_mm),
            "landscape": self.landscape.isChecked() if hasattr(self, "landscape") else True,
            "dpi": self._dpi_value() if hasattr(self, "dpi") else 1200,
            "vector_style": self.vector_style.currentText() if hasattr(self, "vector_style") else "Tabla Color",
            "ctb": self.ctb.currentData() if hasattr(self, "ctb") else "",
            "lineweights": self.lineweights.isChecked() if hasattr(self, "lineweights") else True,
            "linetype_scale": self.linetype_scale.isChecked() if hasattr(self, "linetype_scale") else True,
            "raster_mode": self.raster_mode.currentText() if hasattr(self, "raster_mode") else "Color",
            "fill_mode": self.fill_mode.currentText() if hasattr(self, "fill_mode") else "Color",
            "text_mode": self.text_mode.currentText() if hasattr(self, "text_mode") else "Tabla Color",
            "window": self._window_rect,
        }

    def _apply_state(self, s):
        def set_combo_data(combo, value):
            idx = combo.findData(value)
            if idx >= 0:
                combo.setCurrentIndex(idx)
        set_combo_data(self.area, s.get("area", "extents"))
        custom_paper = s.get("custom_paper_mm", self._custom_paper_mm)
        try:
            self._custom_paper_mm = (float(custom_paper[0]), float(custom_paper[1]))
        except Exception:
            self._custom_paper_mm = (420.0, 297.0)
        if s.get("paper") == "Personalizado" and self.paper.findText("Personalizado") < 0:
            self.paper.addItem("Personalizado")
        for combo, key in ((self.reference, "reference"), (self.scale, "scale"),
                           (self.paper, "paper"), (self.vector_style, "vector_style"),
                           (self.raster_mode, "raster_mode"), (self.fill_mode, "fill_mode"),
                           (self.text_mode, "text_mode")):
            idx = combo.findText(str(s.get(key, "")))
            if idx >= 0:
                combo.setCurrentIndex(idx)
        self.fit.setChecked(bool(s.get("fit", False)))
        self.fixed.setChecked(not self.fit.isChecked())
        self.custom_scale.setValue(float(s.get("custom_scale", 50.0)))
        # The units belong to this drawing, never to the last one printed:
        # a metre drawing followed by a millimetre one came out 1000x wrong.
        unit_mm = float(self._detected_drawing_unit_mm())
        unit_idx = self.drawing_units.findData(unit_mm)
        if unit_idx >= 0:
            self.drawing_units.setCurrentIndex(unit_idx)
        self.landscape.setChecked(bool(s.get("landscape", True)))
        self._set_dpi_value(int(s.get("dpi", 1200)))
        ctb = s.get("ctb", "")
        idx = self.ctb.findData(ctb)
        if idx >= 0:
            self.ctb.setCurrentIndex(idx)
        self.lineweights.setChecked(bool(s.get("lineweights", True)))
        self.linetype_scale.setChecked(bool(s.get("linetype_scale", True)))
        self._window_rect = s.get("window")
        self._update_state()

    def _dpi_value(self):
        try:
            value = self.dpi.currentData()
            return int(value) if value is not None else 1200
        except Exception:
            return 1200

    def _set_dpi_value(self, value):
        try:
            value = int(value)
        except Exception:
            value = 1200
        idx = self.dpi.findData(value)
        if idx < 0:
            idx = self.dpi.findData(1200)
        if idx >= 0:
            self.dpi.setCurrentIndex(idx)

    # ---------- plotting ----------
    def _scale_changed(self, text):
        self.custom_scale.setVisible(text == "Personal" and not self.fit.isChecked())
        self._update_state()

    def _detected_drawing_unit_mm(self):
        """Read the DWG/DXF declared unit, falling back to metres for unitless survey drawings."""
        try:
            from core import units as unit_info
            code = unit_info.insunits(self.document.doc)
            return unit_info.MM_PER_INSUNIT.get(code, 1000.0) if code else 1000.0
        except Exception:
            return 1000.0

    def _drawing_unit_mm(self):
        """Paper-scale conversion uses the unit explicitly selected by the user."""
        try:
            return float(self.drawing_units.currentData())
        except Exception:
            return self._detected_drawing_unit_mm()

    def _mm_per_unit(self):
        if self.fit.isChecked():
            return None
        text = self.scale.currentText()
        if text == "Personal":
            den = self.custom_scale.value()
        else:
            try:
                den = float(text.split(":", 1)[1])
            except Exception:
                den = 50.0
        return self._drawing_unit_mm() / den

    def _safe_window_rect(self):
        """Return the selected plot window with a tiny clipping safety margin.

        Picking the exact corners of an existing rectangle makes its stroke sit
        directly on the clip boundary.  Qt/IngeCAD may then clip half of that
        stroke.  Expand the plot area by 0.35 mm on paper on every side while
        preserving the requested print scale.
        """
        rect = self._window_rect
        if rect is None:
            return None
        try:
            x1, y1, x2, y2 = [float(v) for v in rect]
        except Exception:
            try:
                x1, y1, x2, y2 = (
                    float(rect.left()), float(rect.bottom()),
                    float(rect.right()), float(rect.top()),
                )
            except Exception:
                return rect

        lo_x, hi_x = sorted((x1, x2))
        lo_y, hi_y = sorted((y1, y2))
        mmu = self._mm_per_unit()
        if mmu and mmu > 0:
            margin = 0.35 / mmu
        else:
            # Fit-to-paper has no fixed mm/unit ratio.  Use a very small
            # proportional margin so the selected boundary is still retained.
            span = max(hi_x - lo_x, hi_y - lo_y, 1.0)
            margin = span * 0.001
        return (lo_x - margin, lo_y - margin, hi_x + margin, hi_y + margin)

    def _area_rect(self):
        area = self.area.currentData()
        if area == "view":
            return self.window.viewport._view_world_rect()
        if area == "window":
            return self._safe_window_rect()
        return None

    def _plot_on(self, printer):
        _ensure_plot_backend_compat()
        area = self.area.currentData()
        ctb = self.ctb.currentData() or ""
        restore_xref = _install_xref_ctb_patch(self.document, ctb)
        try:
            if area == "layout" and self.layout_name != "Model":
                pdf_out.plot_layout(self.document, printer, self.layout_name, ctb=ctb)
                return
            # Model space goes through the plugin plotter, which shifts
            # UTM coordinates to a local origin before rendering so the
            # PDF does not lose precision (twisted lines/text).
            active = getattr(self.window, "_active_layout", None)
            if active not in (None, "Model", "model"):
                pdf_out.plot(self.document, printer, layout_name=active,
                             area=self._area_rect(),
                             mm_per_unit=self._mm_per_unit(), ctb=ctb,
                             lineweights=self.lineweights.isChecked())
                return
            from .frame_pdf import plot_model_area
            plot_model_area(
                self.document,
                printer,
                area=self._area_rect(),
                mm_per_unit=self._mm_per_unit(),
                ctb=ctb,
                lineweights=self.lineweights.isChecked(),
            )
        finally:
            restore_xref()

    def _configure_printer(self, printer):
        """Apply page size/orientation/resolution to any QPrinter."""
        from PySide6.QtGui import QPageLayout, QPageSize
        from PySide6.QtCore import QSizeF

        try:
            printer.setResolution(self._dpi_value())
        except Exception:
            pass
        if self.area.currentData() == "layout" and self.layout_name != "Model":
            (w, h), _sheet = pdf_out.layout_sheet(self.document, self.layout_name)
            printer.setPageSize(QPageSize(QSizeF(w, h), QPageSize.Millimeter))
            printer.setFullPage(True)
        else:
            if self.paper.currentText() == "Personalizado" or self.paper.currentText() in EXTRA_PAPER_SIZES_MM:
                w, h = self._paper_dimensions_mm()
                printer.setPageSize(QPageSize(QSizeF(w, h), QPageSize.Millimeter, self.paper.currentText()))
                printer.setFullPage(True)
            else:
                size_id = getattr(QPageSize, self.paper.currentText(), QPageSize.A4)
                printer.setPageSize(QPageSize(size_id))
                printer.setPageOrientation(
                    QPageLayout.Landscape if self.landscape.isChecked() else QPageLayout.Portrait
                )
        return printer

    def _make_pdf_printer(self, path):
        if self.area.currentData() == "layout" and self.layout_name != "Model":
            (w, h), _sheet = pdf_out.layout_sheet(self.document, self.layout_name)
            printer = pdf_out.make_pdf_printer_mm(path, w, h)
        else:
            if self.paper.currentText() == "Personalizado" or self.paper.currentText() in EXTRA_PAPER_SIZES_MM:
                w, h = self._paper_dimensions_mm()
                printer = pdf_out.make_pdf_printer_mm(path, w, h)
            else:
                printer = pdf_out.make_pdf_printer(
                    path, self.paper.currentText(), landscape=self.landscape.isChecked()
                )
        try:
            printer.setResolution(self._dpi_value())
        except Exception:
            pass
        return printer

    def _preview(self):
        if self.area.currentData() == "window" and self._window_rect is None:
            self._pick_window()
            return
        # Use Qt's in-app print preview instead of launching a temporary PDF
        # in an external viewer. This is reliable on Windows and Flatpak and
        # previews the exact same _plot_on() path used for PDF/printing.
        try:
            printer = self._configure_printer(QPrinter(QPrinter.HighResolution))
            dlg = QPrintPreviewDialog(printer, self)
            dlg.setWindowTitle(_t("Vista previa de impresión"))
            dlg.resize(1100, 760)
            dlg.paintRequested.connect(self._plot_on)
            dlg.exec()
        except Exception as exc:
            QMessageBox.critical(self, _t("Vista previa"), _t('No se pudo generar la vista previa.\n\n{a0}: {a1}', a0=type(exc).__name__, a1=exc))

    def _save_pdf(self):
        if self.area.currentData() == "window" and self._window_rect is None:
            self._pick_window()
            return
        from ..print_preflight import confirm_print
        if not confirm_print(self.window, self):
            return
        try:
            from views import file_dialogs

            name = self.document.name if self.document else "plano"
            suggested = f"{Path(name).stem}.pdf"
            path, _selected = file_dialogs.get_save_file(
                self, _t("Guardar PDF"), suggested, "PDF (*.pdf)",
                preferred=self.document.path if self.document else None,
            )
            if not path:
                return
            if not str(path).lower().endswith(".pdf"):
                path = str(path) + ".pdf"

            printer = self._make_pdf_printer(str(path))
            self._plot_on(printer)
            # QPainter.end() in pdf_out.plot() finalises the PDF. Drop the
            # printer reference before checking the file so Windows flushes
            # the output handle as well.
            del printer

            out = Path(path)
            if not out.is_file() or out.stat().st_size <= 0:
                raise OSError(_t('El motor de impresión no creó el archivo: {a0}', a0=path))
            self._persist_last_state()
            self.window.command_line.echo(_t('PDF guardado: {a0}', a0=path))
            QMessageBox.information(self, _t("Imprimir"), _t('PDF guardado correctamente:\n{a0}', a0=path))
        except Exception as exc:
            QMessageBox.critical(self, _t("Guardar PDF"), _t('No se pudo guardar el PDF.\n\n{a0}: {a1}', a0=type(exc).__name__, a1=exc))

    def _publish_frames(self):
        from views import file_dialogs
        from ..print_preflight import confirm_print
        from .frame_dialog import FrameDialog
        from .frame_pdf import find_frames, publish_frames

        title = 'Publicar marcos a PDF'
        try:
            frames,issues = find_frames(self.document)
            if not frames:
                details = '\n\n'+'\n'.join(issues) if issues else ''
                QMessageBox.information(self,_t(title),
                    _t('No hay formatos visibles en el espacio Modelo. Se reconocen los bloques FOR_A0–FOR_A4 '
                    'de la capa ARQ-FORMATO y los formatos insertados desde la Biblioteca DXF.')+details)
                return
            review = FrameDialog(self,frames,issues,self._drawing_unit_mm())
            if review.exec()!=QDialog.DialogCode.Accepted:
                return
            path,_ = file_dialogs.get_save_file(self,_t(title),f'{Path(self.document.name).stem}-planos.pdf',
                                                 'PDF (*.pdf)',preferred=self.document.path)
            if not path:
                return
            path = Path(path)
            if path.suffix.lower()!='.pdf':
                path = Path(str(path)+'.pdf')
                if path.exists() and QMessageBox.question(self,_t(title),_t('¿Sobrescribir {a0}?', a0=path.name))!=QMessageBox.StandardButton.Yes:
                    return
            if not confirm_print(self.window,self):
                return
            # The preparation can refresh a drawing. Use the same reviewed
            # frame list only if the selected frames still have that geometry.
            current,_ = find_frames(self.document)
            current = {frame.handle:frame for frame in current}
            if any(current.get(frame.handle)!=frame for frame,_ in review.pages):
                raise ValueError('Han cambiado los marcos. Abre de nuevo la publicación para revisarlos.')
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                count = publish_frames(self.document,review.pages,path,ctb=self.ctb.currentData() or '',
                                       lineweights=self.lineweights.isChecked(),dpi=self._dpi_value())
            finally:
                QApplication.restoreOverrideCursor()
            self._persist_last_state()
            self.window.command_line.echo(_t('PDF publicado ({a0} hojas): {a1}', a0=count, a1=path))
            QMessageBox.information(self,_t(title),_t('{a0} hojas guardadas en:\n{a1}', a0=count, a1=path))
        except Exception as exc:
            QMessageBox.critical(self,_t(title),_t('No se pudo publicar el PDF.\n\n{a0}', a0=exc))

    def _print(self):
        if self.area.currentData() == "window" and self._window_rect is None:
            self._pick_window()
            return
        from ..print_preflight import confirm_print
        if not confirm_print(self.window, self):
            return
        from PySide6.QtGui import QPageLayout, QPageSize
        from PySide6.QtCore import QSizeF

        printer = QPrinter(QPrinter.HighResolution)
        if self.area.currentData() == "layout" and self.layout_name != "Model":
            (w, h), _sheet = pdf_out.layout_sheet(self.document, self.layout_name)
            printer.setPageSize(QPageSize(QSizeF(w, h), QPageSize.Millimeter))
        else:
            if self.paper.currentText() == "Personalizado" or self.paper.currentText() in EXTRA_PAPER_SIZES_MM:
                w, h = self._paper_dimensions_mm()
                printer.setPageSize(QPageSize(QSizeF(w, h), QPageSize.Millimeter, self.paper.currentText()))
                printer.setFullPage(True)
            else:
                size_id = getattr(QPageSize, self.paper.currentText(), QPageSize.A4)
                printer.setPageSize(QPageSize(size_id))
                printer.setPageOrientation(QPageLayout.Landscape if self.landscape.isChecked() else QPageLayout.Portrait)
        dlg = QPrintDialog(printer, self)
        if dlg.exec():
            self._plot_on(printer)

    def _pick_window(self):
        """Leave this modal dialog so IngeCAD can receive canvas clicks.

        The command wrapper starts IngeCAD's PLOTWINDOW tool and reopens this
        same dialog when the two corners have been picked.  Hiding a dialog
        opened with exec() is not enough: its modal event loop still blocks
        mouse input to the main window.
        """
        idx = self.area.findData("window")
        if idx >= 0:
            self.area.setCurrentIndex(idx)
        self._persist_last_state()
        self.done(PICK_WINDOW)

    def runtime_state(self):
        """State used while temporarily leaving the dialog to pick a window."""
        return self._state_dict()

    def _native_state(self):
        # Map our controls to views.print_dialog.PrintDialog.state().
        try:
            from views.print_dialog import PrintDialog
            probe = PrintDialog(self.window)
            paper_idx = probe.paper.findText(self.paper.currentText()) if self.paper.currentText() != "Personalizado" else 0
            orientation_idx = probe.orientation.findData(self.landscape.isChecked())
            units_idx = probe.units.findData(self._drawing_unit_mm())
            style_idx = probe.style.findData(self.ctb.currentData() or "")
            if self.fit.isChecked():
                scale_idx = 0
                custom = (1.0, 1.0)
            else:
                target = self.scale.currentText()
                scale_idx = -1
                if target != "Personal":
                    try:
                        den = float(target.split(":", 1)[1])
                        for i in range(probe.scale.count()):
                            data = probe.scale.itemData(i)
                            if isinstance(data, tuple) and abs((data[1] / data[0]) - den) < 1e-9:
                                scale_idx = i
                                break
                    except Exception:
                        pass
                if scale_idx < 0:
                    scale_idx = probe.scale.findData("custom")
                custom = (1.0, float(self.custom_scale.value() if target == "Personal" else target.split(":", 1)[1]))
            probe.deleteLater()
            return {
                "paper": max(0, paper_idx),
                "orientation": max(0, orientation_idx),
                "area": self.area.currentData(),
                "scale": max(0, scale_idx),
                "units": max(0, units_idx),
                "style": max(0, style_idx),
                "custom": custom,
                "lineweights": self.lineweights.isChecked(),
                "window": None,
            }
        except Exception:
            return {"area": self.area.currentData(), "window": None}

    # ---------- information ----------
    def _update_state(self, *args):
        self.custom_scale.setVisible(self.scale.currentText() == "Personal" and not self.fit.isChecked())
        is_window = self.area.currentData() == "window"
        self.btn_window.setVisible(is_window)
        ready = (not is_window) or self._window_rect is not None
        self.btn_preview.setEnabled(ready)
        self.btn_pdf.setEnabled(ready)
        self.btn_print.setEnabled(ready)
        paper = self.paper.currentText()
        w, h = self._paper_dimensions_mm()
        self.info_paper.setText(_t('Papel Neto     Anchura: {a0:g} mm     Altura: {a1:g} mm', a0=w, a1=h))

        rect = None
        try:
            if self.area.currentData() == "view":
                rect = self.window.viewport._view_world_rect()
            elif self.area.currentData() == "window" and self._window_rect is not None:
                rect = self._window_rect
            elif self.area.currentData() == "extents":
                from ezdxf import bbox
                entities = list(self.document.current_space()) if hasattr(self.document, "current_space") else list(self.document.doc.modelspace())
                box = bbox.extents(entities, fast=True)
                if box.has_data:
                    rect = (box.extmin.x, box.extmin.y, box.extmax.x, box.extmax.y)
        except Exception:
            rect = None

        if rect is not None:
            try:
                x1, y1, x2, y2 = rect
            except Exception:
                x1, y1, x2, y2 = rect.left(), rect.bottom(), rect.right(), rect.top()
            dw, dh = abs(x2 - x1), abs(y2 - y1)
            self.info_drawing.setText(_t('Dibujo         Anchura: {a0:.3f} u     Altura: {a1:.3f} u', a0=dw, a1=dh))
            mmu = self._mm_per_unit()
            if mmu is None:
                self.info_output.setText(_t("Dibujo a imprimir: ajustado al papel"))
            else:
                self.info_output.setText(_t('Dibujo a imprimir     Anchura: {a0:.1f} mm     Altura: {a1:.1f} mm', a0=dw * mmu, a1=dh * mmu))
        else:
            self.info_drawing.setText(_t("Dibujo: área pendiente de selección"))
            self.info_output.setText(_t("Dibujo a imprimir: —"))

        scale_text = "Ajustar a papel" if self.fit.isChecked() else self.scale.currentText()
        unit_text = self.drawing_units.currentText()
        ctb = self.ctb.currentData() or "Ninguno"
        self.summary.setText(
            _t('ESCALA\n  {a0}\n  Unidad: {a1}\n\nPAPEL\n  {a2} {a3}\n\nESTILO\n  CTB: {a4}\n  Grosores: {a5}\n\nSALIDA\n  Área: {a6}\n  Resolución: {a7} ppp', a0=scale_text, a1=unit_text, a2=paper, a3='apaisado' if self.landscape.isChecked() else 'vertical', a4=ctb, a5='Sí' if self.lineweights.isChecked() else 'No', a6=self.area.currentText(), a7=self._dpi_value())
        )
