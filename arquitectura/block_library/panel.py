"""Dockable / floating library UI for the IngeCAD main window."""
from ..textos import _t
from pathlib import Path
import weakref

from PySide6.QtCore import Qt, QSize, QSettings, QRegularExpression, QTimer, QThreadPool, Slot
from PySide6.QtGui import QIcon, QPixmap, QRegularExpressionValidator
from PySide6.QtWidgets import (QDockWidget, QWidget, QVBoxLayout, QHBoxLayout,
    QLineEdit, QPushButton, QFileDialog, QLabel, QListWidget, QListWidgetItem,
    QMessageBox, QTreeWidget, QTreeWidgetItem, QSplitter, QFrame, QCheckBox, QComboBox, QApplication)

from .model import discover, prepare_block
from .browser_state import LibraryIndex, LibraryHistory, ThumbnailCache, page_slice, path_key
from .thumbnail_worker import ThumbnailJob

_PANELS = weakref.WeakKeyDictionary()

# Restricted to the Biblioteca DXF dock, not the CAD canvas or other dialogs.
# Colours reproduce the established Arquitectura light-theme warm-grey palette.
_LIGHT_LIBRARY_QSS = """
QDockWidget#biblioteca_bloques_dxf_dock {
    background: #E2E0DE; color: #35312E;
}
QDockWidget#biblioteca_bloques_dxf_dock::title {
    background: #E8E5E2; color: #35312E;
    border-bottom: 1px solid #B8B2AC;
    padding: 7px 10px; text-align: left;
}
QWidget#arch_lib_root { background: #E2E0DE; color: #35312E; }
QLabel#arch_lib_folder_name { color: #4B4540; font-weight: 600; }
QLabel#arch_lib_info { color: #6D6660; font-size: 11px; }
QLabel#arch_lib_scale_label, QLabel#arch_lib_rotation_label, QCheckBox#arch_lib_explode {
    color: #4B4540; font-size: 12px;
}
QLineEdit#arch_lib_search, QLineEdit#arch_lib_scale,
QLineEdit#arch_lib_rotation {
    background: #FFFFFF; color: #35312E;
    border: 1px solid #B8B2AC; border-radius: 4px;
    padding: 3px 8px;
    selection-background-color: #CFC5BB; selection-color: #292522;
}
QLineEdit#arch_lib_search:focus, QLineEdit#arch_lib_scale:focus,
QLineEdit#arch_lib_rotation:focus { border: 2px solid #867B73; }
QTreeWidget#arch_lib_folders, QListWidget#arch_lib_thumbnails {
    background: #FFFFFF; color: #35312E;
    border: 1px solid #B8B2AC; border-radius: 3px;
    selection-background-color: #CFC5BB; selection-color: #292522;
}
QTreeWidget#arch_lib_folders::item:selected,
QListWidget#arch_lib_thumbnails::item:selected {
    background: #CFC5BB; color: #292522;
}
QTreeWidget#arch_lib_folders::item:hover,
QListWidget#arch_lib_thumbnails::item:hover {
    background: #F4F2F0;
}
QSplitter#arch_lib_splitter::handle { background: #D4CDC6; }
QFrame#arch_lib_controls {
    background: #DEDAD6;
    border: 1px solid #B8B2AC; border-radius: 5px;
}
QPushButton#arch_lib_folder, QPushButton#arch_lib_insert,
QPushButton#arch_lib_refresh, QPushButton#arch_lib_favorite, QPushButton#arch_lib_create,
QPushButton#arch_lib_previous, QPushButton#arch_lib_next {
    background: #F4F2F0; color: #35312E;
    border: 1px solid #B8B2AC; border-radius: 4px;
    min-height: 26px; padding: 3px 12px;
}
QPushButton#arch_lib_insert { font-weight: 600; }
QPushButton#arch_lib_folder:hover, QPushButton#arch_lib_insert:hover,
QPushButton#arch_lib_refresh:hover, QPushButton#arch_lib_favorite:hover, QPushButton#arch_lib_create:hover,
QPushButton#arch_lib_previous:hover, QPushButton#arch_lib_next:hover {
    background: #D9D2CB; border-color: #9B9189;
}
QPushButton#arch_lib_folder:pressed, QPushButton#arch_lib_insert:pressed,
QPushButton#arch_lib_refresh:pressed, QPushButton#arch_lib_favorite:pressed, QPushButton#arch_lib_create:pressed,
QPushButton#arch_lib_previous:pressed, QPushButton#arch_lib_next:pressed { background: #CFC5BB; }
/* Modern, compact scrollbars ONLY within Biblioteca DXF. The canvas and
   other IngeCAD panels retain their own scrollbars. No classic arrow boxes. */
QScrollBar:vertical {
    background: #EDE9E5; width: 12px; border: 0px; margin: 0px;
}
QScrollBar::handle:vertical {
    background: #B2A8A0; min-height: 34px;
    border: 0px; border-radius: 5px; margin: 2px;
}
QScrollBar::handle:vertical:hover { background: #8F847C; }
QScrollBar::handle:vertical:pressed { background: #776B63; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    background: transparent; border: 0px; height: 0px; width: 0px;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: transparent;
}
QScrollBar:horizontal {
    background: #EDE9E5; height: 12px; border: 0px; margin: 0px;
}
QScrollBar::handle:horizontal {
    background: #B2A8A0; min-width: 34px;
    border: 0px; border-radius: 5px; margin: 2px;
}
QScrollBar::handle:horizontal:hover { background: #8F847C; }
QScrollBar::handle:horizontal:pressed { background: #776B63; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    background: transparent; border: 0px; height: 0px; width: 0px;
}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: transparent;
}
"""


class _LibraryNumberEdit(QLineEdit):
    """Plain editable numeric field, with QDoubleSpinBox-compatible value API.

    The integrated Qt spin boxes added in dev51 could appear blank/uneditable
    on some IngeCAD/Qt combinations. A regular QLineEdit uses the same focus,
    keyboard and palette path as the library search box that works reliably.
    Numbers are validated, accept decimal comma or point and are normalized
    on focus loss. No mouse wheel changes the insertion scale accidentally.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._minimum = -36000.0
        self._maximum = 36000.0
        self._decimals = 3
        self._committed = 0.0
        self.setFocusPolicy(Qt.StrongFocus)
        self.setReadOnly(False)
        self.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.editingFinished.connect(self._finish_edit)
        self._update_validator()
        self.setValue(0.0)

    def setRange(self, minimum, maximum):
        self._minimum, self._maximum = float(minimum), float(maximum)
        if self._minimum > self._maximum:
            raise ValueError('Rango numérico inválido')
        self._update_validator()
        self.setValue(min(self._maximum, max(self._minimum, self._committed)))

    def setDecimals(self, decimals):
        self._decimals = int(decimals)
        self._update_validator()
        self.setValue(self._committed)

    def _update_validator(self):
        # Keep temporary typing states (empty text, '-', '.', '1,') editable.
        sign = '[+-]?' if self._minimum < 0 else r'\+?'
        pattern = (sign + r'(?:[0-9]+(?:[.,][0-9]{0,'
                   + str(self._decimals) + r'})?|[.,][0-9]{0,'
                   + str(self._decimals) + r'})?')
        self.setValidator(QRegularExpressionValidator(
            QRegularExpression(pattern), self))

    def _parse(self):
        text = self.text().strip().replace(',', '.')
        if not text or text in ('+', '-', '.', '+.', '-.'):
            return None
        if '.' in text and len(text.partition('.')[2]) > self._decimals:
            return None
        try:
            value = float(text)
        except ValueError:
            return None
        if not self._minimum <= value <= self._maximum:
            return None
        return value

    def _format(self, value):
        return f'{value:.{self._decimals}f}'.rstrip('0').rstrip('.') or '0'

    def setValue(self, value):
        value = float(value)
        if not self._minimum <= value <= self._maximum:
            raise ValueError('Valor fuera del rango permitido')
        self._committed = value
        self.setText(self._format(value))

    def value(self):
        """Read current typed value even if focus hasn't changed yet."""
        if self.text() == self._format(self._committed):
            return self._committed
        value = self._parse()
        return self._committed if value is None else value

    def _finish_edit(self):
        if self.text() == self._format(self._committed):
            return
        value = self._parse()
        if value is None:
            # Incomplete or out-of-range inputs restore the previous valid value.
            self.setText(self._format(self._committed))
        else:
            self.setValue(value)


class BlockLibraryDock(QDockWidget):
    def __init__(self, ctx):
        super().__init__('Objeto', ctx.host)
        self.setObjectName('biblioteca_bloques_dxf_dock')
        icon_path = Path(__file__).with_name('icons') / 'toolbar_biblioteca.svg'
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))
        self.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.setFeatures(QDockWidget.DockWidgetMovable |
                         QDockWidget.DockWidgetFloatable |
                         QDockWidget.DockWidgetClosable)
        self.ctx = ctx
        self.paths = []
        self.settings = QSettings('IngeCAD', 'biblioteca_bloques')
        self.history = LibraryHistory(self.settings.value('browser_v1', '', type=str))
        self.index = None
        self._results = []
        self._page = 0
        self._selected_path = None
        self._needs_refresh = False
        self._thumb_cache = ThumbnailCache()
        self._thumb_pending = None
        self._thumb_pool = QThreadPool(self)
        self._thumb_pool.setMaxThreadCount(1)
        self._thumb_pool.setExpiryTimeout(1000)
        self._thumb_timer = QTimer(self)
        self._thumb_timer.setSingleShot(True)
        self._thumb_timer.timeout.connect(self._next_thumbnail)
        QApplication.instance().focusChanged.connect(self._focus_changed)
        self._placeholder = QIcon(str(icon_path))
        self._original_qss = self.styleSheet()
        self._light_styled = False

        root = QWidget()
        root.setObjectName('arch_lib_root')
        layout = QVBoxLayout(root)
        layout.setContentsMargins(10, 10, 10, 9)
        layout.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(9)
        self.folder_btn = QPushButton(_t('Carpeta…'))
        self.folder_btn.setObjectName('arch_lib_folder')
        self.folder_btn.clicked.connect(self.pick_folder)
        head.addWidget(self.folder_btn)
        self.folder_label = QLabel(_t('Sin carpeta'))
        self.folder_label.setObjectName('arch_lib_folder_name')
        self.folder_label.setToolTip(_t('Carpeta raíz de la biblioteca'))
        head.addWidget(self.folder_label, 1)
        self.roots = QComboBox()
        self.roots.setToolTip(_t('Cambiar entre las últimas carpetas de biblioteca'))
        self.roots.setMinimumWidth(140)
        self.roots.activated.connect(self._choose_saved_root)
        head.addWidget(self.roots)
        layout.addLayout(head)

        self.search = QLineEdit()
        self.search.setObjectName('arch_lib_search')
        self.search.setPlaceholderText(_t('Buscar por nombre o subcarpeta…'))
        self.search.setMinimumHeight(30)
        self.search.textChanged.connect(self.filter_items)
        self.search.returnPressed.connect(self._insert_first_result)
        layout.addWidget(self.search)
        views = QHBoxLayout()
        self.scope = QComboBox()
        for label, key in (('Todos / carpetas', 'all'), ('Favoritos', 'favorites'),
                           ('Recientes', 'recent')):
            self.scope.addItem(label, key)
        self.scope.currentIndexChanged.connect(self.filter_items)
        views.addWidget(self.scope)
        self.favorite_btn = QPushButton(_t('Añadir a favoritos'))
        self.favorite_btn.setObjectName('arch_lib_favorite')
        self.favorite_btn.setMinimumSize(160, 34)
        self.favorite_btn.setEnabled(False)
        self.favorite_btn.clicked.connect(self._toggle_favorite)
        views.addWidget(self.favorite_btn)
        views.addStretch(1)
        self.create_btn = QPushButton(_t('Crear DXF (WBLOCK)'))
        self.create_btn.setObjectName('arch_lib_create')
        self.create_btn.setMinimumSize(165, 34)
        self.create_btn.setToolTip(_t('Guarda un bloque o una selección como DXF en tu biblioteca; luego pulsa Actualizar.'))
        self.create_btn.clicked.connect(self._create_dxf)
        views.addWidget(self.create_btn)
        layout.addLayout(views)

        # Preserve the original folder tree and seven-column DXF thumbnail grid.
        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.setObjectName('arch_lib_splitter')
        self.splitter.setHandleWidth(6)
        self.folders = QTreeWidget()
        self.folders.setObjectName('arch_lib_folders')
        self.folders.setHeaderHidden(True)
        self.folders.setMinimumWidth(170)
        self.folders.setToolTip(_t('Selecciona una carpeta para mostrar sus bloques DXF'))
        self.folders.currentItemChanged.connect(self._folder_changed)
        self.splitter.addWidget(self.folders)
        self.list = QListWidget()
        self.list.setObjectName('arch_lib_thumbnails')
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setIconSize(QSize(138, 98))
        self.list.setGridSize(QSize(172, 133))
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setWordWrap(True)
        self.list.itemDoubleClicked.connect(lambda _: self.insert_selected())
        self.list.currentItemChanged.connect(self._selection_changed)
        self.list.verticalScrollBar().valueChanged.connect(self._schedule_thumbnails)
        self.list.horizontalScrollBar().valueChanged.connect(self._schedule_thumbnails)
        self.splitter.addWidget(self.list)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([245, 950])
        layout.addWidget(self.splitter, 1)

        self.info = QLabel(_t('Selecciona una carpeta de archivos DXF'))
        self.info.setObjectName('arch_lib_info')
        nav = QHBoxLayout()
        nav.addWidget(self.info, 1)
        self.prev_page = QPushButton(_t('Anterior'))
        self.prev_page.setObjectName('arch_lib_previous')
        self.next_page = QPushButton(_t('Siguiente'))
        self.next_page.setObjectName('arch_lib_next')
        for button in (self.prev_page, self.next_page):
            button.setMinimumSize(100, 34)
        self.prev_page.clicked.connect(lambda: self._show_page(self._page - 1))
        self.next_page.clicked.connect(lambda: self._show_page(self._page + 1))
        self.prev_page.setEnabled(False)
        self.next_page.setEnabled(False)
        nav.addWidget(self.prev_page)
        nav.addWidget(self.next_page)
        layout.addLayout(nav)

        # One visually integrated, compact bottom bar as in the reference.
        controls = QFrame()
        controls.setObjectName('arch_lib_controls')
        opts = QHBoxLayout(controls)
        opts.setContentsMargins(10, 5, 10, 5)
        opts.setSpacing(9)
        scale_label = QLabel(_t('Escala  1:'))
        scale_label.setObjectName('arch_lib_scale_label')
        opts.addWidget(scale_label)
        self.scale = _LibraryNumberEdit()
        self.scale.setObjectName('arch_lib_scale')
        self.scale.setRange(0.001, 100000.0)
        self.scale.setDecimals(6)
        self.scale.setValue(1.0)
        self.scale.setMinimumHeight(28)
        self.scale.setFixedWidth(92)
        self.scale.setToolTip(_t('Escala: escribe un número (p. ej., 1, 0.5 o 0,5)'))
        opts.addWidget(self.scale)

        angle_label = QLabel(_t('Rotación:'))
        angle_label.setObjectName('arch_lib_rotation_label')
        opts.addWidget(angle_label)
        self.angle = _LibraryNumberEdit()
        self.angle.setObjectName('arch_lib_rotation')
        self.angle.setRange(-36000, 36000)
        self.angle.setDecimals(3)
        self.angle.setMinimumHeight(28)
        self.angle.setFixedWidth(92)
        self.angle.setToolTip(_t('Rotación en grados: escribe un número, p. ej., 45 o -90'))
        opts.addWidget(self.angle)
        self.mirror = QCheckBox(_t('Simetría'))
        self.mirror.setToolTip(_t('Simetría local del bloque; durante la inserción, Mayús+Tab'))
        opts.addWidget(self.mirror)
        self.explode = QCheckBox(_t('Descomponer bloque'))
        self.explode.setObjectName('arch_lib_explode')
        self.explode.setChecked(False)
        self.explode.setToolTip(_t('Inserta las entidades independientes, como al descomponer un bloque.'))
        opts.addWidget(self.explode)
        opts.addStretch(1)

        self.insert_btn = QPushButton(_t('Insertar en dibujo'))
        self.insert_btn.setObjectName('arch_lib_insert')
        self.insert_btn.setMinimumWidth(148)
        self.insert_btn.clicked.connect(self.insert_selected)
        opts.addWidget(self.insert_btn)
        self.refresh_btn = QPushButton(_t('Actualizar'))
        self.refresh_btn.setObjectName('arch_lib_refresh')
        self.refresh_btn.clicked.connect(self.reload)
        opts.addWidget(self.refresh_btn)
        layout.addWidget(controls)
        self.setWidget(root)
        # Seven complete icon cells (7 x 172 px), plus layout margins and scrollbar.
        self.resize(1260, 610)
        saved = self.settings.value('folder', '', type=str)
        if saved and Path(saved).is_dir():
            self.set_folder(saved)
        else:
            self._update_roots()

    def apply_theme(self, light):
        """Use Arquitectura's warm palette only in light mode.

        Dark mode restores the original local stylesheet, inheriting IngeCAD's
        own dark palette. No application-level or CAD canvas styles are touched.
        """
        light = bool(light)
        if light == self._light_styled:
            return
        self.setStyleSheet(self._original_qss + ('\n' + _LIGHT_LIBRARY_QSS if light else ''))
        self._light_styled = light

    def pick_folder(self):
        folder = QFileDialog.getExistingDirectory(self, _t('Carpeta de archivos DXF'),
                    self.settings.value('folder', str(Path.home()), type=str))
        if folder:
            self.set_folder(folder)

    def set_folder(self, folder):
        self.folder = Path(folder).absolute()
        self.history.visit_root(self.folder)
        self._save_history()
        self._update_roots()
        self.settings.setValue('folder', str(self.folder))
        self.folder_label.setText(self.folder.name)
        self.folder_label.setToolTip(str(self.folder))
        self.reload()

    def reload(self):
        self._thumb_cache.invalidate()
        self._cancel_thumbnail()
        self.list.clear()
        self.index = None
        self.paths = []
        self._results = []
        if not hasattr(self, 'folder'):
            self.folders.clear()
            return
        try:
            self.paths = discover(self.folder)
        except OSError as exc:
            self.folders.clear()
            self.info.setText(_t('No se pudo leer la biblioteca.'))
            self.prev_page.setEnabled(False)
            self.next_page.setEnabled(False)
            QMessageBox.warning(self, _t('Biblioteca DXF'), _t(str(exc)))
            return
        self.index = LibraryIndex(self.folder, self.paths)
        # Build the tree only from folders containing DXFs, including their
        # ancestor folders; selecting the root displays every block.
        previous = self._selected_folder()
        self.folders.blockSignals(True)
        self.folders.clear()
        root_item = QTreeWidgetItem([f'Todos los bloques ({len(self.paths)})'])
        root_item.setData(0, Qt.UserRole, str(self.folder))
        self.folders.addTopLevelItem(root_item)
        nodes = {self.folder: root_item}
        counts = {self.folder: len(self.paths)}
        for path in self.paths:
            chain = []
            parent = path.parent
            while parent != self.folder and parent not in nodes:
                chain.append(parent)
                parent = parent.parent
            for directory in reversed(chain):
                item = QTreeWidgetItem([directory.name])
                item.setData(0, Qt.UserRole, str(directory))
                nodes[directory.parent].addChild(item)
                nodes[directory] = item
            for directory in [path.parent, *path.parent.parents]:
                if directory == self.folder:
                    break
                if directory in nodes:
                    counts[directory] = counts.get(directory, 0) + 1
        for directory, node in nodes.items():
            if directory != self.folder:
                node.setText(0, f'{directory.name} ({counts.get(directory, 0)})')
        root_item.setExpanded(True)
        current = nodes.get(previous, root_item)
        self.folders.setCurrentItem(current)
        self.folders.blockSignals(False)
        self.filter_items()

    def _selected_folder(self):
        item = self.folders.currentItem()
        return Path(item.data(0, Qt.UserRole)) if item else getattr(self, 'folder', None)

    def _folder_changed(self, *_):
        self.filter_items()

    def _save_history(self):
        self.settings.setValue('browser_v1', self.history.dump())

    def _update_roots(self):
        self.roots.blockSignals(True)
        self.roots.clear()
        for root in self.history.roots:
            self.roots.addItem(Path(root).name or root, root)
            self.roots.setItemData(self.roots.count() - 1, root, Qt.ToolTipRole)
        if hasattr(self, 'folder'):
            i = self.roots.findData(path_key(self.folder))
            self.roots.setCurrentIndex(i)
        self.roots.blockSignals(False)

    def _choose_saved_root(self, index):
        root = self.roots.itemData(index)
        if root and Path(root).is_dir():
            self.set_folder(root)
        elif root:
            QMessageBox.warning(self, _t('Biblioteca DXF'), _t('La carpeta ya no está disponible.'))
            self._update_roots()

    def _create_dxf(self):
        # Reuse the native command, including its file dialog and Retain default.
        if self.ctx.document is None:
            QMessageBox.information(self, _t('Biblioteca DXF'), _t('Abre primero un dibujo.'))
            return
        self.hide()
        self.ctx.host.viewport.setFocus()
        self.ctx.start_tool('WBLOCK')

    def filter_items(self, *_):
        if self.index is None:
            return
        directory = self._selected_folder()
        self._results = self.index.find(self.search.text(), directory,
                                        self.scope.currentData(), self.history)
        self._show_page(0, preserve=True)

    def _show_page(self, page, preserve=False):
        selected = self.selected_path() if preserve else None
        self._page, pages, visible = page_slice(self._results, page)
        if self._thumb_pending is not None and self._thumb_pending[1] not in visible:
            self._cancel_thumbnail()
        self.list.blockSignals(True)
        self.list.clear()
        keep = None
        for path in visible:
            label = ('★ ' if self.history.is_favorite(path) else '') + path.stem
            item = QListWidgetItem(label)
            item.setIcon(self._placeholder)
            item.setData(Qt.UserRole, str(path))
            item.setToolTip(str(path.relative_to(self.folder)))
            cached = self._thumb_cache.get(path)
            if cached is not None:
                self._apply_thumbnail(item, *cached)
            self.list.addItem(item)
            if path == selected:
                keep = item
        if keep is not None:
            self.list.setCurrentItem(keep)
        self.list.blockSignals(False)
        if keep is None:
            self.list.scrollToTop()
        self._selection_changed()
        self.prev_page.setEnabled(self._page > 0)
        self.next_page.setEnabled(self._page + 1 < pages)
        self.info.setText(_t('{a0} resultados · {a1} DXF en total · Página {a2}/{a3}', a0=len(self._results), a1=len(self.paths), a2=self._page + 1, a3=pages))
        self._schedule_thumbnails()

    def _selection_changed(self, *_):
        path = self.selected_path()
        self.favorite_btn.setEnabled(path is not None)
        self.favorite_btn.setText(_t('Quitar de favoritos') if path and self.history.is_favorite(path)
                                  else _t('Añadir a favoritos'))
        if path is not None and path != self._selected_path:
            scale, rotation, mirror = self.history.transform(path)
            self.scale.setValue(scale)
            self.angle.setValue(rotation)
            self.mirror.setChecked(mirror)
        self._selected_path = path

    def _toggle_favorite(self):
        path = self.selected_path()
        if path is None:
            return
        self.history.toggle_favorite(path)
        self._save_history()
        if self.scope.currentData() == 'favorites' and not self.history.is_favorite(path):
            self.filter_items()
        else:
            self.list.currentItem().setText(('★ ' if self.history.is_favorite(path) else '') + path.stem)
            self._selection_changed()

    def _insert_first_result(self):
        if self.list.currentItem() is None and self.list.count():
            self.list.setCurrentRow(0)
        if self.list.currentItem() is not None:
            self.insert_selected()

    def _thumbnail_allowed(self):
        if not self.isVisible() or QApplication.activeModalWidget() is not None:
            return False
        focus = QApplication.focusWidget()
        return focus is not None and (focus is self or self.isAncestorOf(focus))

    def _cancel_thumbnail(self):
        self._thumb_timer.stop()
        if self._thumb_pending is not None:
            # Keep the Event, not the QRunnable: Qt auto-deletes completed jobs.
            self._thumb_pending[3].set()

    def _focus_changed(self, *_):
        if not self._thumbnail_allowed():
            self._cancel_thumbnail()
        else:
            self._schedule_thumbnails()

    def _schedule_thumbnails(self, *_):
        if (hasattr(self, 'list') and self._thumbnail_allowed()
                and self._thumb_pending is None and not self._thumb_timer.isActive()):
            self._thumb_timer.start(0)

    def _next_thumbnail(self):
        if not self._thumbnail_allowed() or self._thumb_pending is not None:
            return
        viewport = self.list.viewport().rect()
        for row in range(self.list.count()):
            item = self.list.item(row)
            if item.data(Qt.UserRole + 1) or not self.list.visualItemRect(item).intersects(viewport):
                continue
            path = Path(item.data(Qt.UserRole))
            cached = self._thumb_cache.get(path)
            if cached is not None:
                self._apply_thumbnail(item, *cached)
                continue
            job = ThumbnailJob(self._thumb_cache.epoch, path)
            job.signals.done.connect(self._thumbnail_finished, Qt.QueuedConnection)
            self._thumb_pending = (job.epoch, path, job.signals, job.cancelled)
            self._thumb_pool.start(job)
            return

    def _apply_thumbnail(self, item, icon, error):
        item.setData(Qt.UserRole + 1, True)
        if icon is not None:
            item.setIcon(icon)
        if error:
            path = Path(item.data(Qt.UserRole))
            item.setToolTip(_t('{a0}\nNo se pudo previsualizar: {a1}', a0=path.name, a1=error))

    @Slot(int, object, object, str, bool)
    def _thumbnail_finished(self, epoch, path, image, error, cancelled):
        pending, self._thumb_pending = self._thumb_pending, None
        if (not cancelled and pending is not None and not pending[3].is_set()
                and epoch == self._thumb_cache.epoch):
            # QPixmap/QIcon are GUI-only; the worker returned a plain QImage.
            icon = QIcon(QPixmap.fromImage(image)) if image is not None else None
            self._thumb_cache.put(epoch, path, (icon, error))
            for row in range(self.list.count()):
                item = self.list.item(row)
                if item.data(Qt.UserRole) == str(path):
                    self._apply_thumbnail(item, icon, error)
                    break
        self._schedule_thumbnails()

    def showEvent(self, event):
        super().showEvent(event)
        if getattr(self, '_needs_refresh', False):
            self._needs_refresh = False
            self.filter_items()
        self._schedule_thumbnails()

    def hideEvent(self, event):
        if hasattr(self, '_thumb_timer'):
            self._cancel_thumbnail()
        super().hideEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, '_thumb_timer'):
            self._schedule_thumbnails()

    def selected_path(self):
        item = self.list.currentItem()
        return Path(item.data(Qt.UserRole)) if item else None

    def _record_placement(self, path, scale, rotation, mirror):
        if self.history.record(path, scale, rotation, mirror):
            self._save_history()
            if self.selected_path() == path:
                self.scale.setValue(abs(scale))
                self.angle.setValue(rotation % 360)
                self.mirror.setChecked(mirror)
            self._needs_refresh = self.scope.currentData() == 'recent'

    def insert_selected(self):
        path = self.selected_path()
        if not path:
            QMessageBox.information(self, _t('Biblioteca DXF'), _t('Selecciona primero un bloque.'))
            return
        try:
            if self.isFloating():
                self.hide()
            name = prepare_block(self.ctx, path)
            # Dedicated INSERT subclass shows a real virtual DXF INSERT
            # under the cursor, with Ctrl+click=45-degree rotation, Shift+click=mirror.
            from .placement import LibraryInsertTool, install_placement_keys
            from tools.blocks import InsertTool
            LibraryInsertTool._next_scale = self.scale.value()
            LibraryInsertTool._next_rotation = self.angle.value()
            LibraryInsertTool._next_explode = self.explode.isChecked()
            LibraryInsertTool._next_mirror = self.mirror.isChecked()
            dock_ref = weakref.ref(self)
            def recorded(scale, rotation, mirror):
                dock = dock_ref()
                if dock is not None:
                    dock._record_placement(path, scale, rotation, mirror)
            LibraryInsertTool._next_record = recorded
            InsertTool._preset_name = name  # inherited INSERT.start() reads this
            try:
                self.ctx.start_tool('BLIBPLACE')
            finally:
                LibraryInsertTool.reset_preset()
                InsertTool._preset_name = None
            if not isinstance(getattr(self.ctx.host.tools, 'tool', None), LibraryInsertTool):
                self.show()
                return
            install_placement_keys(self.ctx.host)
            self.ctx.host.viewport.setFocus()
            self.ctx.echo(_t('Bloque {a0}: indique el punto de inserción.', a0=path.name))
        except Exception as exc:
            self.show()
            QMessageBox.critical(self, _t('No se pudo insertar el bloque'), _t(str(exc)))


def show_library(ctx):
    host = ctx.host
    dock = _PANELS.get(host)
    first_open = dock is None
    if first_open:
        dock = BlockLibraryDock(ctx)
        host.addDockWidget(Qt.RightDockWidgetArea, dock)
        _PANELS[host] = dock
    else:
        dock.ctx = ctx
    # Open detached every time, even when Qt restored an old docked position.
    if not dock.isFloating():
        dock.setFloating(True)
    dock.show()
    if first_open:
        # Float before sizing: Qt may otherwise restore the docked width.
        # Keep it within the available screen on smaller displays.
        from PySide6.QtWidgets import QApplication
        screen = dock.screen() or QApplication.primaryScreen()
        available = screen.availableGeometry() if screen else None
        desired_width = 1260
        desired_height = 610
        if available is not None:
            desired_width = min(desired_width, max(400, available.width() - 40))
            desired_height = min(desired_height, max(320, available.height() - 50))
        dock.resize(desired_width, desired_height)
    # Apply the current Arquitectura theme also to docks created after startup.
    # Theme switches while the library remains open are handled by interface_theme.
    from .. import interface_theme
    active = interface_theme.active_interface_theme()
    dock.apply_theme(active == 'claro')
    dock.raise_()
    dock.activateWindow()
    dock.search.setFocus(Qt.OtherFocusReason)
    dock._schedule_thumbnails()
    return dock


def refresh_library_panels(light):
    """Apply a running theme switch to any currently open library windows."""
    for dock in list(_PANELS.values()):
        try:
            dock.apply_theme(light)
        except RuntimeError:  # A floating window may have been closed.
            pass
