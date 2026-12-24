# SPDX-License-Identifier: GPL-3.0-or-later
"""Persistent Qt UI theme for IngeCAD Arquitectura.

Keep CAD drawing colours and the graphics scene separate from widget styling.
The dark option restores the host application's original palette and QSS.
"""
from __future__ import annotations

from weakref import WeakKeyDictionary

from . import host_theme

# Exact original Qt icons and tab styles are restored in dark mode.
_ORIGINAL_BUTTON_ICONS = WeakKeyDictionary()
_ORIGINAL_MENU_ACTION_ICONS = WeakKeyDictionary()
_ORIGINAL_FLYOUT_ICONS = WeakKeyDictionary()
_ORIGINAL_TAB_STYLES = WeakKeyDictionary()
_ORIGINAL_DOC_CONTAINERS = WeakKeyDictionary()
_ORIGINAL_DOCUMENT_PALETTES = WeakKeyDictionary()
_ORIGINAL_DOC_STRIP_STYLES = WeakKeyDictionary()
# Covers custom document bars made from QToolButtons/QPushButtons instead of QTabBar.
_ORIGINAL_CUSTOM_DOCUMENT_STYLES = WeakKeyDictionary()
# IngeCAD 0.8.0 views.document_tabs.FileTabBar has its own hard-coded dark
# stylesheet (QWidget#file_tabs) that defeats application and QTabBar QSS.
_ORIGINAL_NATIVE_FILE_TABS = WeakKeyDictionary()
# IngeCAD 0.8.0 gives its model/layout tabs and status toggles dark local
# styles in MainWindow. Keep originals for exact dark-theme restoration.
_ORIGINAL_BOTTOM_BUTTON_STYLES = WeakKeyDictionary()
_ORIGINAL_LAYOUT_REFRESH = WeakKeyDictionary()
_ORIGINAL_COMMANDLINE_STATE = WeakKeyDictionary()
_ORIGINAL_SIDEBAR_HANDLE_QSS = WeakKeyDictionary()
_ORIGINAL_SCALE_POPUP_STYLES = WeakKeyDictionary()

# Specific host dialogs have dark local styling that overrides QApplication QSS.
# Restore their exact styling when switching back to dark mode.
_ORIGINAL_LINETYPE_DIALOG_STYLES = WeakKeyDictionary()
_LINETYPE_DIALOG_WATCHER = None
_ORIGINAL_OPTIONS_TAB_STYLES = WeakKeyDictionary()
_ORIGINAL_TEXT_WINDOW_STYLES = WeakKeyDictionary()
_ORIGINAL_LOADING_STYLES = WeakKeyDictionary()

_SETTING = 'plugins/arquitectura/interface_theme'
_ICON_SIZE_SETTING = 'plugins/arquitectura/toolbar_icon_size'
_DEFAULT_ICON_SIZE = 18
_ICON_SIZES = (18, 24, 32)
_ORIGINAL = None
_APPLIED = None


def active_interface_theme():
    """Current UI mode, including a saved mode before plugin startup."""
    host = host_theme.host()
    if host is not None:
        return 'oscuro' if host.is_dark() else 'claro'
    if _APPLIED in ('claro', 'oscuro'):
        return _APPLIED
    from PySide6.QtCore import QSettings
    return QSettings().value(_SETTING, 'oscuro', type=str)


def _refresh_library_panels_if_loaded(light):
    """Only update open library panels: changing themes must not load the GUI."""
    import sys
    panel = sys.modules.get(f'{__package__}.block_library.panel')
    if panel is not None:
        panel.refresh_library_panels(light)
# Some IngeCAD docks have their own stylesheet, which takes precedence over
# QApplication styles. Keep their exact styles so dark mode can restore them.
_DOCK_STYLES = WeakKeyDictionary()
# Widgets with an explicit local dark QSS must be styled individually: a
# stylesheet on the dock cannot override a stylesheet on a child widget.
_LOCAL_STYLES = WeakKeyDictionary()

_LIGHT_QSS = '''
QMainWindow, QDialog, QMenuBar, QMenu, QStatusBar, QToolBar,
QDockWidget, QDockWidget::title, QTabWidget::pane, QGroupBox,
QScrollArea, QFrame {
    color: #35312E; background-color: #E2E0DE;
}
QToolBar {
    background-color: #E2E0DE;
    border-top: 1px solid #F5F3F1;
    border-bottom: 1px solid #B8B2AC;
    spacing: 2px;
}
QToolBar::separator {
    background: #B8B2AC;
    width: 1px;
    margin: 2px 4px;
}
QMenuBar::item:selected, QMenu::item:selected {
    background-color: #D4CDC6; color: #292522;
}
QMenu::item:disabled { color: #807A75; }
/* Keep the original toolbar button spacing from 0.39.16.
   Removing padding/margins in 0.39.17 compressed the toolbar and made
   icons appear smaller. Match the bar background without shrinking buttons. */
QToolBar QToolButton {
    background-color: #E2E0DE; color: #35312E;
    border: 1px solid #E2E0DE; border-radius: 3px;
    padding: 2px; margin: 1px;
}
QToolBar QToolButton:hover {
    background-color: #D9D2CB; border-color: #9B9189;
}
QToolBar QToolButton:pressed, QToolBar QToolButton:checked {
    background-color: #CFC5BB; border-color: #9B9189;
}
QToolBar QToolButton:disabled {
    background-color: #E2E0DE; color: #807A75;
    border-color: #E2E0DE;
}
/* Other buttons retain normal contrast outside the toolbars. */
QToolButton {
    background-color: #ffffff; color: #35312E;
    border: 1px solid #B8B2AC; border-radius: 3px;
}
QToolButton:hover { background-color: #D9D2CB; border-color: #9B9189; }
QToolButton:pressed, QToolButton:checked {
    background-color: #CFC5BB; border-color: #9B9189;
}
QPushButton, QComboBox, QSpinBox, QDoubleSpinBox,
QLineEdit, QTextEdit, QPlainTextEdit, QTextBrowser,
QTreeView, QTreeWidget, QListView, QListWidget, QTableView, QTableWidget,
QTabBar::tab {
    background-color: #ffffff; color: #35312E;
    border: 1px solid #B8B2AC; border-radius: 3px;
    selection-background-color: #CFC5BB;
    selection-color: #292522;
}
/* Selectores de capas y vistas: relieve sin modificar geometría. */
QToolBar QComboBox, QToolBar QSpinBox, QToolBar QDoubleSpinBox {
    background-color: #ffffff;
    color: #35312E;
    border: 1px solid #9B9189;
    border-radius: 2px;
}
QToolBar QComboBox:hover, QToolBar QSpinBox:hover,
QToolBar QDoubleSpinBox:hover {
    background-color: #F4F2F0;
    border-color: #9B9189;
}
QToolBar QComboBox::drop-down {
    background-color: #E8E5E2;
    border-left: 1px solid #B8B2AC;
}
/* More breathing room for text controls in regular dialogs only.
   Do not resize QToolBar buttons or CAD drawing views. */
QDialog QPushButton {
    min-height: 26px;
    padding: 5px 13px;
    font-size: 12px;
}
QDialog QComboBox, QDialog QSpinBox, QDialog QDoubleSpinBox {
    min-height: 24px;
    padding: 3px 7px;
    font-size: 12px;
}
QDialog QLabel { color: #35312E; }
QPushButton:hover, QTabBar::tab:selected {
    background-color: #D9D2CB;
}
QPushButton:pressed { background-color: #CFC5BB; }
QTreeView::item:selected, QTreeWidget::item:selected,
QListView::item:selected, QListWidget::item:selected,
QTableView::item:selected, QTableWidget::item:selected {
    background-color: #CFC5BB; color: #292522;
}
QHeaderView::section {
    background-color: #E8E5E2; color: #35312E;
    border: 1px solid #B8B2AC; padding: 3px;
}
QStatusBar {
    background-color: #E2E0DE; color: #4B4540;
    border-top: 1px solid #B8B2AC;
}
QStatusBar QLabel {
    color: #4B4540;
    background-color: transparent;
}
QScrollBar:vertical, QScrollBar:horizontal { background: #E2E0DE; }
QToolTip {
    background-color: #ffffff; color: #35312E;
    border: 1px solid #B8B2AC;
}
'''

# IngeCAD's layer dock can set an explicit dark QSS on its own container.
# A local style on the dock has higher priority than QApplication's QSS;
# apply it only inside docks (never to the CAD canvas).
_LIGHT_DOCK_QSS = '''
QDockWidget, QWidget, QFrame, QTabWidget, QTabWidget::pane,
QScrollArea, QAbstractScrollArea, QHeaderView,
QTreeView, QTreeWidget, QListView, QListWidget,
QTableView, QTableWidget {
    background-color: #E2E0DE; color: #35312E;
}
QTreeView, QTreeWidget, QListView, QListWidget,
QTableView, QTableWidget, QLineEdit, QTextEdit, QPlainTextEdit {
    background-color: #ffffff; color: #35312E;
    selection-background-color: #CFC5BB; selection-color: #292522;
    alternate-background-color: #E2E0DE;
}
QTreeView::item:selected, QTreeWidget::item:selected,
QListView::item:selected, QListWidget::item:selected,
QTableView::item:selected, QTableWidget::item:selected {
    background-color: #CFC5BB; color: #292522;
}
QHeaderView::section {
    background-color: #E8E5E2; color: #35312E;
    border: 1px solid #B8B2AC;
}
QTabBar::tab { background-color: #E8E5E2; color: #35312E; }
QTabBar::tab:selected { background-color: #ffffff; }
/* Panel-tab horizontal bar, not the CAD canvas scrollbar. */
QScrollBar:horizontal {
    height: 8px; border: 0; margin: 0; background: #E2E0DE;
}
QScrollBar::handle:horizontal {
    background: #B8B2AC; border: 0; border-radius: 3px; min-width: 22px;
}
QScrollBar::handle:horizontal:hover { background: #9B9189; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px; border: 0; background: transparent;
}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: transparent;
}
QTabBar::scroller { background: #E2E0DE; }
QTabBar QToolButton {
    background: #DEDAD6; border: 1px solid #B8B2AC;
    border-radius: 2px; padding: 0;
    min-width: 14px; max-width: 18px;
}
QTabBar QToolButton:hover { background: #D4CDC6; }
QToolButton {
    background-color: #ffffff; color: #35312E;
    border: 1px solid #B8B2AC; border-radius: 3px;
    padding: 2px; margin: 1px;
}
QToolButton:hover { background-color: #D9D2CB; border-color: #9B9189; }
QToolButton:pressed, QToolButton:checked {
    background-color: #CFC5BB; border-color: #9B9189;
}
QPushButton, QComboBox {
    background-color: #F4F2F0; color: #35312E;
}
'''


# Applied only to dock descendants and the command history/input controls.
# No QGraphicsView/QOpenGLWidget selectors: drawing colours belong to the host.
_LIGHT_LOCAL_QSS = """
QWidget, QFrame, QAbstractScrollArea, QAbstractItemView,
QTabWidget, QTabWidget::pane, QTabBar,
QTableView, QTreeView, QListView, QHeaderView {
    background-color: #E2E0DE; color: #35312E;
}
QAbstractItemView, QTableView, QTreeView, QListView,
QPlainTextEdit, QTextEdit, QLineEdit, QComboBox {
    background-color: #ffffff; color: #35312E;
    selection-background-color: #CFC5BB; selection-color: #292522;
}
QHeaderView::section {
    background-color: #E8E5E2; color: #35312E;
    border: 1px solid #B8B2AC;
}
QTableView::item, QTreeView::item, QListView::item {
    color: #35312E; background-color: #ffffff;
}
QTableView::item:alternate, QTreeView::item:alternate {
    color: #35312E; background-color: #E2E0DE;
}
QAbstractItemView::item:selected {
    background-color: #CFC5BB; color: #292522;
}
QTabBar::tab { background-color: #E8E5E2; color: #35312E; }
QTabBar::tab:selected { background-color: #ffffff; }
QToolButton {
    background-color: #ffffff; color: #35312E;
    border: 1px solid #B8B2AC; border-radius: 3px;
    padding: 2px; margin: 1px;
}
QToolButton:hover { background-color: #D9D2CB; border-color: #9B9189; }
QToolButton:pressed, QToolButton:checked {
    background-color: #CFC5BB; border-color: #9B9189;
}
"""

_LIGHT_COMMAND_QSS = """
QPlainTextEdit, QTextEdit, QLineEdit {
    background-color: #ffffff; color: #35312E;
    selection-background-color: #CFC5BB; selection-color: #292522;
    border: 1px solid #B8B2AC;
}
"""

_LIGHT_COMPACT_COMMANDLINE_QSS = """
QWidget#CommandLine {
    background-color: #E2E0DE;
    border-top: 1px solid #B8B2AC;
}
QWidget#arch_compact_command_row {
    background-color: #E2E0DE;
}
QWidget#arch_compact_command_row QLabel#arch_command_status_label {
    background: transparent;
    color: #35312E;
    border: none;
    padding: 0 0 0 6px;
}
QWidget#CommandLine QLineEdit {
    background-color: #ffffff;
    color: #35312E;
    border: 1px solid #B8B2AC;
    border-radius: 4px;
    padding: 2px 8px;
    min-height: 22px;
    max-height: 22px;
}
QWidget#CommandLine QLineEdit:focus {
    border-color: #9B9189;
}
QToolButton#arch_command_history_button {
    background-color: #ffffff;
    color: #4B4540;
    border: 1px solid #B8B2AC;
    border-radius: 4px;
    padding: 1px 6px;
    min-width: 22px;
    max-width: 22px;
    min-height: 22px;
    max-height: 22px;
}
QToolButton#arch_command_history_button:hover {
    background-color: #D9D2CB;
    border-color: #9B9189;
}
QToolButton#arch_command_history_button:pressed {
    background-color: #CFC5BB;
    border-color: #9B9189;
}
"""


_LIGHT_NATIVE_COMMANDLINE_QSS = """
QWidget#CommandLine {
    background-color: #E2E0DE;
    border-top: 1px solid #B8B2AC;
}
QWidget#CommandLine QPlainTextEdit {
    background-color: #ffffff;
    color: #35312E;
    border: 1px solid #B8B2AC;
    selection-background-color: #CFC5BB;
}
QWidget#CommandLine QLineEdit {
    background-color: #ffffff;
    color: #35312E;
    border: 1px solid #B8B2AC;
    padding: 2px 6px;
    selection-background-color: #CFC5BB;
}
/* Native transcript scrollbar: thin, integrated, without three tall
   platform-default arrow buttons visible in the compact history. */
QWidget#CommandLine QPlainTextEdit QScrollBar:vertical {
    width: 7px;
    margin: 0;
    border: 0;
    background: #E2E0DE;
}
QWidget#CommandLine QPlainTextEdit QScrollBar::handle:vertical {
    background: #B8B2AC;
    min-height: 14px;
    border: 0;
    border-radius: 3px;
}
QWidget#CommandLine QPlainTextEdit QScrollBar::handle:vertical:hover {
    background: #9B9189;
}
QWidget#CommandLine QPlainTextEdit QScrollBar::add-line:vertical,
QWidget#CommandLine QPlainTextEdit QScrollBar::sub-line:vertical {
    height: 0px;
    background: transparent;
    border: 0;
}
QWidget#CommandLine QPlainTextEdit QScrollBar::add-page:vertical,
QWidget#CommandLine QPlainTextEdit QScrollBar::sub-page:vertical {
    background: transparent;
}
"""


# Host toolbar artwork is often pale blue on a dark application background.
# QSS cannot recolour a QIcon: recolour only low-saturation ink in an icon
# pixmap, not the CAD canvas or the bright warning / GML icons.
def _light_icon(icon, size):
    from PySide6.QtGui import QIcon, QColor, QPixmap, QImage
    width = max(18, min(48, size.width()))
    height = max(18, min(48, size.height()))
    source = icon.pixmap(width, height, QIcon.Normal, QIcon.Off)
    if source.isNull():
        return icon
    image = source.toImage().convertToFormat(QImage.Format_ARGB32)
    changed = False
    for y in range(image.height()):
        for x in range(image.width()):
            color = image.pixelColor(x, y)
            if color.alpha() < 20:
                continue
            r, g, b = color.red(), color.green(), color.blue()
            maximum, minimum = max(r, g, b), min(r, g, b)
            saturation = maximum - minimum
            # Leave saturated icons (orange GML, red padlocks, green symbols)
            # and very dark outlines unchanged.
            light_blue = (b >= r and b >= g and saturation <= 115)
            near_gray = saturation <= 42
            if (near_gray or light_blue) and maximum >= 135:
                # Warm charcoal creates legible strokes on light surfaces.
                target = QColor('#35312E') if light_blue and saturation > 22 else QColor('#4B4540')
                target.setAlpha(color.alpha())
                image.setPixelColor(x, y, target)
                changed = True
    if not changed:
        return icon
    new_icon = QIcon(QPixmap.fromImage(image))
    return new_icon


def active_toolbar_icon_size() -> int:
    """Shared toolbar size, independent of the current colour theme."""
    from PySide6.QtCore import QSettings
    try:
        size = int(QSettings().value(_ICON_SIZE_SETTING, _DEFAULT_ICON_SIZE))
    except (TypeError, ValueError, OverflowError):
        return _DEFAULT_ICON_SIZE
    return size if size in _ICON_SIZES else _DEFAULT_ICON_SIZE


def _style_toolbar_icons(toolbar, light, size):
    from PySide6.QtWidgets import QToolButton
    from pathlib import Path
    from .icon_styles import active_icon_style,monochrome_icon,toolbar_artwork

    paths=toolbar_artwork() if toolbar.objectName().startswith('plugin_arquitectura_') else {}
    mono=bool(paths) and active_icon_style()=='monocromo'
    if host_theme.host() is not None:
        light=False  # the host already adapts the icons to its theme
    toolbar.setIconSize(size)
    for button in toolbar.findChildren(QToolButton):
        # QWidgetActions (including the plugin's flyouts) do not necessarily
        # inherit QToolBar.iconSize, unlike ordinary QAction buttons.
        button.setIconSize(size)
        if button.objectName() in ('arquitectura_text_sizes', 'arquitectura_dimensions'):
            # Keep the split click target, but use a small unobtrusive arrow.
            arrow = (Path(__file__).parent / 'icons' / 'flyout_chevron.svg').as_posix()
            button.setStyleSheet((
                'QToolButton::menu-button { width: 14px; border: 0px; background: transparent; } '
                'QToolButton::menu-arrow { image: url("' + arrow + '"); width: 6px; height: 4px; } '
                'QToolButton::menu-indicator { image: url("' + arrow + '"); width: 6px; height: 4px; }'
            ) if light else '')
        action=button.defaultAction()
        key=action.property('plugin_key') if action is not None else button.objectName()
        alternate=monochrome_icon(paths.get(key),size,light) if mono else None
        if light or alternate is not None:
            original=_ORIGINAL_BUTTON_ICONS.get(button) or button.icon()
            if original.isNull():
                continue
            _ORIGINAL_BUTTON_ICONS[button]=original
            button.setIcon(alternate if alternate is not None else _light_icon(original,size))
        elif button in _ORIGINAL_BUTTON_ICONS:
            button.setIcon(_ORIGINAL_BUTTON_ICONS.pop(button))
        menu=button.menu()
        if paths and menu is not None:
            from PySide6.QtCore import QSize
            menu_size=QSize(18,18)
            for entry in menu.actions():
                original=_ORIGINAL_FLYOUT_ICONS.get(entry) or entry.icon()
                alternate=monochrome_icon(paths.get(entry.property('plugin_key')),menu_size,light) if mono else None
                if alternate is not None or light:
                    _ORIGINAL_FLYOUT_ICONS[entry]=original
                    entry.setIcon(alternate if alternate is not None else _light_icon(original,menu_size))
                elif entry in _ORIGINAL_FLYOUT_ICONS:
                    entry.setIcon(_ORIGINAL_FLYOUT_ICONS.pop(entry))


def refresh_toolbar_icons(toolbar):
    """Apply the current size/theme to a toolbar rebuilt after startup."""
    from PySide6.QtCore import QSize
    size = active_toolbar_icon_size()
    _style_toolbar_icons(toolbar, active_interface_theme() == 'claro', QSize(size, size))


def _update_toolbar_icons(app, light):
    """Apply the saved icon size in either theme; tint only in light mode."""
    from PySide6.QtCore import QSize
    from PySide6.QtWidgets import QMainWindow, QToolBar
    pixels = active_toolbar_icon_size()
    size = QSize(pixels, pixels)
    if not light:
        for button, icon in list(_ORIGINAL_BUTTON_ICONS.items()):
            try:
                button.setIcon(icon)
            except RuntimeError:
                pass
        _ORIGINAL_BUTTON_ICONS.clear()
    widgets = app.allWidgets()
    # Give future native/plugin toolbars the same default through their
    # QMainWindow. Existing bars may have an explicit size from dev80+.
    for window in widgets:
        if isinstance(window, QMainWindow) and window.findChild(QToolBar) is not None:
            window.setIconSize(size)
    for toolbar in widgets:
        if isinstance(toolbar, QToolBar):
            _style_toolbar_icons(toolbar, light, size)


def set_toolbar_icon_size(size: int) -> bool:
    """Resize live toolbars without changing the theme or CAD document."""
    if size not in _ICON_SIZES:
        raise ValueError('Tamano de iconos no admitido')
    QSettings, _QColor, _QPalette, QApplication, _QDockWidget = _qt()
    app = QApplication.instance()
    if app is None:
        return False
    QSettings().setValue(_ICON_SIZE_SETTING, size)
    _update_toolbar_icons(app, active_interface_theme() == 'claro')
    return True


def _toolbar_icon_size_command(ctx, size):
    if set_toolbar_icon_size(size):
        ctx.echo(f'Interfaz de usuario: iconos de {size} px.')
    else:
        ctx.echo('No se ha podido cambiar el tamano: interfaz Qt no disponible.')


def small_toolbar_icons_command(ctx, *args):
    _toolbar_icon_size_command(ctx, 18)


def large_toolbar_icons_command(ctx, *args):
    _toolbar_icon_size_command(ctx, 24)


def giant_toolbar_icons_command(ctx, *args):
    _toolbar_icon_size_command(ctx, 32)


def _update_menu_icons(app, light):
    """Retint drop-down menu icons so they keep contrast on the warm light UI."""
    from PySide6.QtCore import QSize
    from PySide6.QtWidgets import QMenu
    if not light:
        for action, icon in list(_ORIGINAL_MENU_ACTION_ICONS.items()):
            try:
                action.setIcon(icon)
            except RuntimeError:
                pass
        _ORIGINAL_MENU_ACTION_ICONS.clear()
        return

    default_size = QSize(18, 18)
    for menu in app.allWidgets():
        if not isinstance(menu, QMenu):
            continue
        try:
            size = menu.iconSize()
        except AttributeError:
            size = default_size
        if not size.isValid() or size.width() <= 0 or size.height() <= 0:
            size = default_size
        for action in menu.actions():
            if action in _ORIGINAL_FLYOUT_ICONS:
                continue
            try:
                original = action.icon()
            except RuntimeError:
                continue
            if original.isNull():
                continue
            if action not in _ORIGINAL_MENU_ACTION_ICONS:
                _ORIGINAL_MENU_ACTION_ICONS[action] = original
            original = _ORIGINAL_MENU_ACTION_ICONS[action]
            action.setIcon(_light_icon(original, size))


def _style_document_strip(bar, light):
    """Theme the narrow document-tab strip without touching the CAD canvas.

    IngeCAD can host a QTabBar in a separate QWidget whose own dark QSS
    overrides the application's light palette. Only restyle the immediate
    parent if it has the dimensions of a tab strip. The previous stylesheet,
    palette and fill flag are restored exactly when selecting dark mode.
    """
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QMainWindow, QDockWidget, QGraphicsView

    parent = bar.parentWidget()
    if parent is None or isinstance(parent, (QMainWindow, QDockWidget, QGraphicsView)):
        return
    # Avoid inadvertently restyling the whole central drawing container.
    if not 0 < parent.height() <= 72 or parent.height() > max(bar.height() * 3, 28):
        return
    if not light:
        return
    if parent not in _ORIGINAL_DOC_STRIP_STYLES:
        _ORIGINAL_DOC_STRIP_STYLES[parent] = (
            parent.styleSheet(), QPalette(parent.palette()), parent.autoFillBackground()
        )
    original, original_palette, _fill = _ORIGINAL_DOC_STRIP_STYLES[parent]
    pal = QPalette(original_palette)
    for role, value in ((QPalette.Window, '#E2E0DE'),
                        (QPalette.WindowText, '#35312E'),
                        (QPalette.Base, '#E2E0DE'),
                        (QPalette.Text, '#35312E')):
        pal.setColor(role, QColor(value))
    parent.setPalette(pal)
    parent.setAutoFillBackground(True)
    # A direct QWidget background selector styles only the strip's own panel,
    # not its descendants; leave sizing, margins and layout untouched.
    parent.setStyleSheet(original + "\nbackground-color: #E2E0DE; color: #35312E;")


def _is_document_label(text):
    """Find open-document captions without matching ordinary command buttons."""
    caption = (text or '').strip().casefold()
    return (caption.startswith(('sin nombre', 'sin título', 'untitled', 'drawing'))
            or caption.endswith(('.dxf', '.dwg', '.dgn')))


def _style_custom_document_strip(app, light):
    """Handle IngeCAD's custom document strip, if it is not a QTabBar.

    Only style a shallow horizontal QWidget in the central drawing region.
    Never traverse into the drawing viewport or alter toolbar geometry.
    """
    from PySide6.QtGui import QPalette, QColor
    from PySide6.QtWidgets import (
        QWidget, QTabBar, QToolButton, QPushButton, QLabel,
        QMainWindow, QDockWidget, QToolBar, QGraphicsView, QAbstractScrollArea
    )
    if not light:
        for widget, (style, palette, fill) in list(_ORIGINAL_CUSTOM_DOCUMENT_STYLES.items()):
            try:
                widget.setStyleSheet(style)
                widget.setPalette(palette)
                widget.setAutoFillBackground(fill)
            except RuntimeError:
                pass
        _ORIGINAL_CUSTOM_DOCUMENT_STYLES.clear()
        return

    candidates = []
    for widget in app.allWidgets():
        if not isinstance(widget, (QToolButton, QPushButton, QLabel)):
            continue
        if not _is_document_label(widget.text()):
            continue
        # A command or toolbar button that happens to have a similar name
        # must not trigger a whole-window restyle.
        ancestors = list(_parents(widget))
        if any(isinstance(parent, (QToolBar, QDockWidget, QGraphicsView))
               for parent in ancestors):
            continue
        for parent in ancestors[:5]:
            if isinstance(parent, (QMainWindow, QAbstractScrollArea, QTabBar)):
                break
            # Custom tab strip itself is short; a drawing viewport is not.
            if not 12 <= parent.height() <= 45 or parent.width() < 80:
                continue
            if parent.width() >= 350 and parent.height() >= 42:
                continue
            candidates.append((parent, widget))
            break

    for strip, button in candidates:
        controls = [strip] + [w for w in strip.findChildren(QWidget)
                              if isinstance(w, (QToolButton, QPushButton, QLabel))]
        for widget in controls:
            if widget not in _ORIGINAL_CUSTOM_DOCUMENT_STYLES:
                _ORIGINAL_CUSTOM_DOCUMENT_STYLES[widget] = (
                    widget.styleSheet(), QPalette(widget.palette()),
                    widget.autoFillBackground()
                )
            original_style, original_palette, _fill = _ORIGINAL_CUSTOM_DOCUMENT_STYLES[widget]
            pal = QPalette(original_palette)
            pal.setColor(QPalette.Window, QColor('#E2E0DE'))
            pal.setColor(QPalette.WindowText, QColor('#35312E'))
            pal.setColor(QPalette.Button, QColor('#E2E0DE'))
            pal.setColor(QPalette.ButtonText, QColor('#35312E'))
            widget.setPalette(pal)
            widget.setAutoFillBackground(True)
            if widget is strip:
                style = 'background-color: #E2E0DE; color: #35312E;'
            elif isinstance(widget, (QToolButton, QPushButton)):
                style = ('background-color: #E8E5E2; color: #35312E; '
                         'border: 1px solid #B8B2AC; border-radius: 2px;')
            else:
                style = 'background-color: #E2E0DE; color: #35312E;'
            widget.setStyleSheet(original_style + '\n' + style)
            widget.update()


_LIGHT_NATIVE_FILE_TABS_QSS = """
/* Exact IngeCAD 0.8.0 widget: views.document_tabs.FileTabBar. */
QWidget#file_tabs {
    background-color: #E2E0DE;
    color: #35312E;
}
QWidget#file_tabs QToolButton {
    background-color: #E8E5E2;
    color: #35312E;
    border: 1px solid #B8B2AC;
    border-bottom: none;
    padding: 2px 10px;
    font-size: 11px;
}
QWidget#file_tabs QToolButton:hover {
    background-color: #D4CDC6;
    color: #292522;
}
QWidget#file_tabs QToolButton:checked {
    background-color: #ffffff;
    color: #292522;
    font-weight: bold;
}
QWidget#file_tabs QToolButton#file_tab_close {
    padding: 2px 4px;
    border-left: none;
}
"""


def _update_native_file_tabs(app, light):
    """Override the actual IngeCAD file-tab strip, not unrelated toolbars.

    FileTabBar.__init__ installs its own dark QSS (background #1e1e22).
    That local QSS takes precedence over QApplication and parent styles.
    Replacing that one widget's QSS is reliable and preserves its geometry.
    The original is restored verbatim when switching back to dark mode.
    """
    from PySide6.QtWidgets import QWidget
    if not light:
        for bar, original in list(_ORIGINAL_NATIVE_FILE_TABS.items()):
            try:
                bar.setStyleSheet(original)
            except RuntimeError:
                pass
        _ORIGINAL_NATIVE_FILE_TABS.clear()
        return
    for bar in app.allWidgets():
        if not isinstance(bar, QWidget) or bar.objectName() != 'file_tabs':
            continue
        # A unique identifier from views/document_tabs.py, with a defensive
        # check against other widgets accidentally using the same name.
        if type(bar).__name__ != 'FileTabBar':
            continue
        if bar not in _ORIGINAL_NATIVE_FILE_TABS:
            _ORIGINAL_NATIVE_FILE_TABS[bar] = bar.styleSheet()
        if bar.styleSheet() != _LIGHT_NATIVE_FILE_TABS_QSS:
            bar.setStyleSheet(_LIGHT_NATIVE_FILE_TABS_QSS)
        bar.update()


def _update_tab_bars(app, light):
    """Style document tabs and dock tabs independently; restore on dark."""
    from PySide6.QtWidgets import QTabBar, QTabWidget
    _style_custom_document_strip(app, light)
    if not light:
        for container, (style, palette, fill) in list(_ORIGINAL_DOC_STRIP_STYLES.items()):
            try:
                container.setStyleSheet(style)
                container.setPalette(palette)
                container.setAutoFillBackground(fill)
            except RuntimeError:
                pass
        _ORIGINAL_DOC_STRIP_STYLES.clear()
        for bar, (palette, fill) in list(_ORIGINAL_DOCUMENT_PALETTES.items()):
            try:
                bar.setAutoFillBackground(fill)
                bar.setPalette(palette)
            except RuntimeError:
                pass
        _ORIGINAL_DOCUMENT_PALETTES.clear()
        for container, original in list(_ORIGINAL_DOC_CONTAINERS.items()):
            try:
                container.setStyleSheet(original)
            except RuntimeError:
                pass
        _ORIGINAL_DOC_CONTAINERS.clear()
        for bar, original in list(_ORIGINAL_TAB_STYLES.items()):
            try:
                bar.setStyleSheet(original)
            except RuntimeError:
                pass
        _ORIGINAL_TAB_STYLES.clear()
        return
    for bar in app.allWidgets():
        if not isinstance(bar, QTabBar):
            continue
        labels = ' '.join(bar.tabText(i).lower() for i in range(bar.count()))
        is_dock = any(word in labels for word in ('capas', 'propiedades', 'paleta', 'xref'))
        is_document = any(word in labels for word in ('sin nombre', 'sin título', 'untitled', '.dxf', '.dwg', '.dgn'))
        if not (is_dock or is_document):
            continue
        if bar not in _ORIGINAL_TAB_STYLES:
            _ORIGINAL_TAB_STYLES[bar] = bar.styleSheet()
        if is_dock:
            style = """
QTabBar { background: #E2E0DE; }
QTabBar::tab {
    background: #DEDAD6; color: #4B4540;
    border: 1px solid #B8B2AC;
    padding: 4px 6px; margin: 0 1px;
    min-width: 34px;
}
QTabBar::tab:selected {
    background: #ffffff; color: #292522;
    border-bottom-color: #ffffff; font-weight: bold;
}
QTabBar::tab:hover { background: #D4CDC6; }
QTabBar::scroller { background: #E2E0DE; }
QTabBar QToolButton {
    background: #DEDAD6; border: 1px solid #B8B2AC;
    border-radius: 2px; padding: 0;
    min-width: 14px; max-width: 18px;
}
QTabBar QToolButton:hover { background: #D4CDC6; }
"""
        else:
            style = """
QTabBar { background-color: #E2E0DE; color: #35312E; border: 0; }
QTabBar::scroller { background-color: #E2E0DE; }
QTabBar::tab {
    background: #E8E5E2; color: #35312E;
    border: 1px solid #B8B2AC;
    padding: 4px 12px; margin: 1px 2px 0 0;
}
QTabBar::tab:selected {
    background: #ffffff; color: #292522;
    border-bottom-color: #ffffff; font-weight: bold;
}
QTabBar::tab:hover { background: #D4CDC6; }
"""
        bar.setStyleSheet(_ORIGINAL_TAB_STYLES[bar] + '\n' + style)
        if is_document:
            from PySide6.QtGui import QColor, QPalette
            # Some host tab strips use palette colours rather than CSS.
            # Save the complete original palette once for dark-mode restoration.
            if bar not in _ORIGINAL_DOCUMENT_PALETTES:
                _ORIGINAL_DOCUMENT_PALETTES[bar] = (QPalette(bar.palette()), bar.autoFillBackground())
            palette = QPalette(_ORIGINAL_DOCUMENT_PALETTES[bar][0])
            for role, color in ((QPalette.Window, '#E2E0DE'),
                                (QPalette.WindowText, '#35312E'),
                                (QPalette.Base, '#E2E0DE'),
                                (QPalette.Text, '#35312E')):
                palette.setColor(role, QColor(color))
            bar.setPalette(palette)
            bar.setAutoFillBackground(True)
            _style_document_strip(bar, True)
        # The host can paint the strip around the tabs separately from
        # QTabBar. Restrict overrides to a real document QTabWidget to avoid
        # changing docking layout or toolbars.
        if is_document:
            parent = bar.parentWidget()
            if isinstance(parent, QTabWidget):
                if parent not in _ORIGINAL_DOC_CONTAINERS:
                    _ORIGINAL_DOC_CONTAINERS[parent] = parent.styleSheet()
                parent.setStyleSheet(_ORIGINAL_DOC_CONTAINERS[parent] + """
QTabWidget::pane { background-color: #ffffff; border: 0; }
QTabWidget QTabBar { background-color: #E2E0DE; }
QTabWidget QTabBar::tab { color: #35312E; background-color: #E8E5E2; }
QTabWidget QTabBar::tab:selected { color: #292522; background-color: #ffffff; }
""")

# Scope these rules to the two IngeCAD linetype dialogs only. The white
# background and dark ink are essential for the "Aspecto" preview column.
_LIGHT_LINETYPE_DIALOG_QSS = """
QDialog { background-color: #E2E0DE; color: #292522; }
QLabel, QCheckBox, QGroupBox { color: #292522; }
QTableView, QTableWidget, QTreeView, QTreeWidget, QListView {
    background-color: #ffffff; color: #292522;
    alternate-background-color: #F4F2F0;
    selection-background-color: #CFC5BB; selection-color: #292522;
    gridline-color: #B8B2AC; border: 1px solid #B8B2AC;
}
QTableView::item, QTableWidget::item, QTreeView::item {
    color: #292522; background-color: #ffffff;
}
QTableView::item:alternate, QTableWidget::item:alternate {
    color: #292522; background-color: #F4F2F0;
}
QTableView::item:selected, QTableWidget::item:selected,
QTreeView::item:selected { background-color: #CFC5BB; color: #292522; }
QHeaderView::section {
    color: #292522; background-color: #E8E5E2;
    border: 1px solid #B8B2AC; padding: 3px;
}
QPushButton, QComboBox { background-color: #ffffff; color: #292522;
    border: 1px solid #B8B2AC; }
"""


def _is_linetype_dialog(widget):
    from PySide6.QtWidgets import QDialog
    if not isinstance(widget, QDialog):
        return False
    title = (widget.windowTitle() or '').casefold()
    return ('tipo de línea' in title or 'tipos de línea' in title or
            'tipo de linea' in title or 'tipos de linea' in title)


def _set_linetype_dialog_style(dialog):
    """Apply and remember local overrides, including live-created child views."""
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QAbstractItemView, QHeaderView
    if _APPLIED != 'claro' or not _is_linetype_dialog(dialog):
        return
    if dialog not in _ORIGINAL_LINETYPE_DIALOG_STYLES:
        _ORIGINAL_LINETYPE_DIALOG_STYLES[dialog] = dialog.styleSheet()
    # QSS on the dialog generally reaches its descendants, but explicit local
    # styles on tables can override it. Adjust their palettes without writing
    # to the model or changing the linetype itself.
    dialog.setStyleSheet(_ORIGINAL_LINETYPE_DIALOG_STYLES[dialog] + '\n' + _LIGHT_LINETYPE_DIALOG_QSS)
    for child in dialog.findChildren(QAbstractItemView):
        if child not in _ORIGINAL_LINETYPE_DIALOG_STYLES:
            _ORIGINAL_LINETYPE_DIALOG_STYLES[child] = (child.styleSheet(), QPalette(child.palette()))
        original_style, original_palette = _ORIGINAL_LINETYPE_DIALOG_STYLES[child]
        palette = QPalette(original_palette)
        for role, value in ((QPalette.Base, '#ffffff'), (QPalette.AlternateBase, '#F4F2F0'),
                            (QPalette.Text, '#292522'), (QPalette.WindowText, '#292522'),
                            (QPalette.Highlight, '#CFC5BB'), (QPalette.HighlightedText, '#292522')):
            palette.setColor(role, QColor(value))
        child.setPalette(palette)
        child.setStyleSheet(original_style + '\n' + _LIGHT_LINETYPE_DIALOG_QSS)
        child.viewport().update()
        for header in child.findChildren(QHeaderView):
            header.viewport().update()


def _restore_linetype_dialogs():
    from PySide6.QtWidgets import QAbstractItemView
    for widget, original in list(_ORIGINAL_LINETYPE_DIALOG_STYLES.items()):
        try:
            if isinstance(widget, QAbstractItemView):
                style, palette = original
                widget.setStyleSheet(style)
                widget.setPalette(palette)
            else:
                widget.setStyleSheet(original)
        except RuntimeError:
            pass
    _ORIGINAL_LINETYPE_DIALOG_STYLES.clear()


_LIGHT_OPTIONS_TABS_QSS = """
QTabBar { background: #E2E0DE; }
QTabBar::tab {
    background: #E8E5E2; color: #35312E;
    border: 1px solid #B8B2AC;
    border-bottom-color: #B8B2AC;
    border-radius: 3px 3px 0 0;
    padding: 6px 12px;
    margin-right: 3px;
    font-size: 12px;
}
QTabBar::tab:selected {
    background: #ffffff; color: #292522;
    border-bottom-color: #ffffff;
    font-weight: bold;
}
QTabBar::tab:hover:!selected {
    background: #D4CDC6;
}
QTabBar QToolButton {
    background: #E8E5E2; color: #4B4540;
    border: 1px solid #B8B2AC;
}
"""

_LIGHT_TEXT_WINDOW_QSS = """
QPlainTextEdit {
    background-color: #ffffff;
    color: #35312E;
    border: 1px solid #B8B2AC;
    selection-background-color: #CFC5BB;
    selection-color: #292522;
    font-family: monospace;
    font-size: 12px;
}
"""


_LIGHT_LOADING_QSS = """
#loadingWindow { background: #E2E0DE; border: 1px solid #9B9189; }
#loadingWindow QLabel { background: transparent; color: #35312E; border: none; }
#loadingWindow QLabel#title { font-weight: bold; color: #292522; }
#loadingWindow QLabel#elapsed { color: #625C57; }
#loadingWindow QProgressBar { background: #F7F5F3; border: 1px solid #B8B2AC; }
#loadingWindow QProgressBar::chunk { background: #70665D; }
#loadingWindow QPushButton { background: #FFFFFF; color: #35312E; border: 1px solid #B8B2AC; border-radius: 3px; padding: 3px 8px; }
#loadingWindow QPushButton:hover { background: #D9D2CB; border-color: #9B9189; }
"""


def _style_loading_window(widget):
    if type(widget).__name__ != 'LoadingWindow' or widget.objectName() != 'loadingWindow':
        return
    if widget not in _ORIGINAL_LOADING_STYLES:
        _ORIGINAL_LOADING_STYLES[widget] = widget.styleSheet()
    if widget.styleSheet() != _LIGHT_LOADING_QSS:
        widget.setStyleSheet(_LIGHT_LOADING_QSS)


def _style_special_dialog(dialog):
    """Style only the known IngeCAD dialogs created after plugin load."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QPlainTextEdit, QTabBar

    name = type(dialog).__name__
    if name in ('OptionsDialog', 'DraftingSettingsDialog'):
        tabs = getattr(dialog, 'tabs', None)
        if tabs is None:
            return
        bar = tabs.tabBar()
        if bar not in _ORIGINAL_OPTIONS_TAB_STYLES:
            _ORIGINAL_OPTIONS_TAB_STYLES[bar] = (
                bar.styleSheet(), bar.usesScrollButtons(), bar.expanding(),
                bar.elideMode()
            )
        original, _scroll, _expanding, _elide = _ORIGINAL_OPTIONS_TAB_STYLES[bar]
        if bar.styleSheet() != original + '\n' + _LIGHT_OPTIONS_TABS_QSS:
            bar.setStyleSheet(original + '\n' + _LIGHT_OPTIONS_TABS_QSS)
        bar.setUsesScrollButtons(True)
        bar.setExpanding(False)
        bar.setElideMode(Qt.ElideNone)
        # Do not widen the dialogs or change their layout, as the tabs can scroll.
    elif name == 'QDialog' and dialog.windowTitle() in ('Ventana de texto de IngeCAD', 'IngeCAD Text Window'):
        # F2's editor gets a local hard-coded dark stylesheet from the host.
        for editor in dialog.findChildren(QPlainTextEdit):
            if editor not in _ORIGINAL_TEXT_WINDOW_STYLES:
                _ORIGINAL_TEXT_WINDOW_STYLES[editor] = editor.styleSheet()
            original = _ORIGINAL_TEXT_WINDOW_STYLES[editor]
            if editor.styleSheet() != original + '\n' + _LIGHT_TEXT_WINDOW_QSS:
                editor.setStyleSheet(original + '\n' + _LIGHT_TEXT_WINDOW_QSS)


def _restore_special_dialogs():
    for widget, style in list(_ORIGINAL_LOADING_STYLES.items()):
        try: widget.setStyleSheet(style)
        except RuntimeError: pass
    _ORIGINAL_LOADING_STYLES.clear()
    for bar, (style, scroll, expanding, elide) in list(_ORIGINAL_OPTIONS_TAB_STYLES.items()):
        try:
            bar.setStyleSheet(style)
            bar.setUsesScrollButtons(scroll)
            bar.setExpanding(expanding)
            bar.setElideMode(elide)
        except RuntimeError:
            pass
    _ORIGINAL_OPTIONS_TAB_STYLES.clear()
    for editor, style in list(_ORIGINAL_TEXT_WINDOW_STYLES.items()):
        try:
            editor.setStyleSheet(style)
        except RuntimeError:
            pass
    _ORIGINAL_TEXT_WINDOW_STYLES.clear()


def _watch_linetype_dialogs(app, light):
    """Theme relevant host dialogs when opened after saved theme is restored."""
    global _LINETYPE_DIALOG_WATCHER
    from PySide6.QtCore import QObject, QEvent, QTimer
    from PySide6.QtWidgets import QDialog
    if _LINETYPE_DIALOG_WATCHER is None:
        class DialogWatcher(QObject):
            def eventFilter(self, obj, event):
                if event.type() == QEvent.Show and _APPLIED == 'claro':
                    if type(obj).__name__ == 'LoadingWindow':
                        # Show is before paint; do not flash the dark original.
                        _style_loading_window(obj)
                    elif isinstance(obj, QDialog):
                        def apply_on_open(dialog=obj):
                            try:
                                _style_special_dialog(dialog)
                                if _is_linetype_dialog(dialog):
                                    _set_linetype_dialog_style(dialog)
                            except RuntimeError:
                                pass
                        QTimer.singleShot(0, apply_on_open)
                return False
        _LINETYPE_DIALOG_WATCHER = DialogWatcher(app)
        app.installEventFilter(_LINETYPE_DIALOG_WATCHER)
    if light:
        for widget in app.topLevelWidgets():
            _style_loading_window(widget)
            if isinstance(widget, QDialog):
                _style_special_dialog(widget)
                if _is_linetype_dialog(widget):
                    _set_linetype_dialog_style(widget)
    else:
        _restore_special_dialogs()
        _restore_linetype_dialogs()


def _apply_local_styles(app, light, QDockWidget):
    """Theme locally styled dock children and command widgets, reversibly.

    Host panels frequently style their inner QWidget directly, so QSS on
    QApplication and QDockWidget does not reach them. Do not touch graphics
    views, their viewports or the underlying CAD scene.
    """
    from PySide6.QtWidgets import (
        QAbstractItemView, QAbstractScrollArea, QLineEdit,
        QPlainTextEdit, QTextEdit, QGraphicsView,
    )
    if not light:
        for widget, original in list(_LOCAL_STYLES.items()):
            try:
                widget.setStyleSheet(original)
            except RuntimeError:
                pass
        _LOCAL_STYLES.clear()
        return

    docks = [w for w in app.allWidgets() if isinstance(w, QDockWidget)]
    library_docks = [d for d in docks if d.objectName() == 'biblioteca_bloques_dxf_dock']
    for widget in app.allWidgets():
        # Biblioteca DXF has its own scoped theme, including its input bar.
        if any(widget is d or d.isAncestorOf(widget) for d in library_docks):
            continue
        # Never style the drawing view nor its children.
        if isinstance(widget, QGraphicsView):
            continue
        if any(isinstance(parent, QGraphicsView) for parent in _parents(widget)):
            continue
        dock_child = any(widget is d or d.isAncestorOf(widget) for d in docks)
        # Preserve untouched host widgets outside docks. Outside the docks,
        # restyle only command editors, not ordinary dialog line edits.
        cmd_editor = isinstance(widget, (QPlainTextEdit, QTextEdit)) and (
            'command' in (widget.objectName() or '').lower()
            or 'console' in (widget.objectName() or '').lower()
            or 'history' in (widget.objectName() or '').lower()
        )
        if not dock_child and not cmd_editor:
            continue
        # A dock can contain a custom painted drawing preview. Skip it.
        if dock_child and (widget is not next((d for d in docks if widget is d), None)):
            if not widget.styleSheet() and not isinstance(widget, (QAbstractItemView, QAbstractScrollArea, QLineEdit, QPlainTextEdit, QTextEdit)):
                continue
        if widget not in _LOCAL_STYLES:
            _LOCAL_STYLES[widget] = widget.styleSheet()
        qss = _LIGHT_LOCAL_QSS if dock_child else _LIGHT_COMMAND_QSS
        widget.setStyleSheet(_LOCAL_STYLES[widget] + '\n' + qss)


def _show_command_history_dialog(command_line):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QDialog, QPlainTextEdit, QVBoxLayout

    dialog = getattr(command_line, '_arch_history_dialog', None)
    editor = getattr(command_line, '_arch_history_dialog_editor', None)
    try:
        alive = dialog is not None and editor is not None
        if alive:
            dialog.windowTitle()
    except RuntimeError:
        alive = False
    if not alive:
        dialog = QDialog(command_line.window())
        dialog.setWindowTitle('Historial de comandos')
        dialog.resize(760, 320)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(8, 8, 8, 8)
        editor = QPlainTextEdit(dialog)
        editor.setReadOnly(True)
        editor.setLineWrapMode(QPlainTextEdit.NoWrap)
        layout.addWidget(editor)
        command_line._arch_history_dialog = dialog
        command_line._arch_history_dialog_editor = editor
    editor.setPlainText(command_line.history.toPlainText())
    cursor = editor.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    editor.setTextCursor(cursor)
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()


def _sync_command_status_label(command_line):
    from PySide6.QtCore import Qt

    label = getattr(command_line, '_arch_status_label', None)
    if label is None:
        return
    prompt_open = getattr(command_line, '_prompt_open', False)
    lines = [line.strip() for line in command_line.history.toPlainText().splitlines() if line.strip()]
    text = ''
    if prompt_open and getattr(command_line, '_last_prompt', '').strip():
        text = getattr(command_line, '_last_prompt', '').strip()
    elif lines:
        text = lines[-1]
    if not text:
        text = 'Introduzca comando(s)'
    label.setText(text)
    label.setToolTip(text)


def _populate_command_history_menu(command_line):
    from PySide6.QtWidgets import QMenu

    button = getattr(command_line, '_arch_history_button', None)
    if button is None:
        return
    menu = button.menu()
    if menu is None:
        menu = QMenu(button)
        button.setMenu(menu)
    menu.clear()
    history = list(getattr(command_line.input, '_history', []))
    if history:
        for text in reversed(history[-12:]):
            caption = text if len(text) <= 56 else text[:53] + '…'
            action = menu.addAction(caption)
            action.setToolTip(text)
            action.triggered.connect(
                lambda _checked=False, value=text, cl=command_line: (
                    cl.input.setFocus(),
                    cl.input.setText(value),
                    cl.input.setCursorPosition(len(value))
                )
            )
    else:
        action = menu.addAction('Sin comandos recientes')
        action.setEnabled(False)
    menu.addSeparator()
    menu.addAction('Ver historial completo…',
                   lambda cl=command_line: _show_command_history_dialog(cl))


def _update_command_line_widgets(app, light):
    """Show the native IngeCAD history and prompt in a three-line light bar.

    Earlier versions replaced the native command bar with a single compact
    row, hiding the command transcript. Reuse the original QPlainTextEdit and
    _PromptEdit, keeping their focus shortcuts, context menus and signals.
    """
    from PySide6.QtWidgets import QWidget

    def restore(command_line):
        state = _ORIGINAL_COMMANDLINE_STATE.get(command_line)
        if state is None:
            return
        try:
            command_line.history.setVisible(state['history_visible'])
            command_line.history.setFixedHeight(state['history_height'])
            command_line.input.setPlaceholderText(state['placeholder'])
            command_line.setMinimumHeight(state['minimum_height'])
            command_line.setMaximumHeight(state['maximum_height'])
            command_line.setStyleSheet(state['stylesheet'])
            layout = command_line.layout()
            if layout is not None:
                layout.setSpacing(state['layout_spacing'])
        except RuntimeError:
            pass

    if not light:
        for command_line in list(_ORIGINAL_COMMANDLINE_STATE):
            restore(command_line)
        _ORIGINAL_COMMANDLINE_STATE.clear()
        return

    for host in app.topLevelWidgets():
        command_line = getattr(host, 'command_line', None)
        if command_line is None or not isinstance(command_line, QWidget):
            continue
        layout = command_line.layout()
        if layout is None or not hasattr(command_line, 'history') or not hasattr(command_line, 'input'):
            continue
        if command_line not in _ORIGINAL_COMMANDLINE_STATE:
            _ORIGINAL_COMMANDLINE_STATE[command_line] = {
                'history_visible': command_line.history.isVisible(),
                'history_height': command_line.history.height(),
                'placeholder': command_line.input.placeholderText(),
                'minimum_height': command_line.minimumHeight(),
                'maximum_height': command_line.maximumHeight(),
                'layout_spacing': layout.spacing(),
                'stylesheet': command_line.styleSheet(),
            }
        # Three visible transcript rows, plus the native input field below.
        # Use Qt font metrics so the setting remains readable at differing DPI.
        history = command_line.history
        metrics = history.fontMetrics()
        line_height = max(12, metrics.lineSpacing())
        history.setFixedHeight(3 * line_height + 8)
        history.show()
        layout.setSpacing(1)
        command_line.setMinimumHeight(0)
        command_line.setMaximumHeight(16777215)
        command_line.setStyleSheet(_LIGHT_NATIVE_COMMANDLINE_QSS)


def _parents(widget):
    parent = widget.parentWidget()
    while parent is not None:
        yield parent
        parent = parent.parentWidget()


def _qt():
    from PySide6.QtCore import QSettings
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QApplication, QDockWidget
    return QSettings, QColor, QPalette, QApplication, QDockWidget


_LIGHT_SCALE_POPUP_QSS = """
QComboBox {
    color: #35312E;
    background-color: #F4F2F0;
    border: 1px solid #B8B2AC;
    border-radius: 3px;
}
QComboBox:hover, QComboBox:on {
    background-color: #D9D2CB;
    border-color: #9B9189;
}
QComboBox::drop-down {
    width: 17px;
    background-color: #E8E5E2;
    border-left: 1px solid #B8B2AC;
}
QComboBox QAbstractItemView {
    background-color: #ffffff;
    color: #35312E;
    border: 1px solid #B8B2AC;
    selection-background-color: #CFC5BB;
    selection-color: #292522;
    outline: none;
}
QComboBox QAbstractItemView::item {
    padding: 5px 12px;
    min-height: 24px;
}
QComboBox QAbstractItemView::item:selected {
    background-color: #CFC5BB;
    color: #292522;
}
QComboBox QScrollBar:vertical {
    background: #E2E0DE;
    width: 12px;
}
QComboBox QScrollBar::handle:vertical {
    background: #9B9189;
    border-radius: 4px;
    min-height: 24px;
}
"""


def _update_scale_popup_style(app, light):
    """Restyle only the annotation scale selector popup in IngeCAD 0.8.0.

    Keep the status-bar combo at its original width and position: only the
    drop-down list gets a wider, readable presentation. All state restores
    exactly when the user returns to the dark theme.
    """
    from PySide6.QtWidgets import QComboBox
    if not light:
        for combo, saved in list(_ORIGINAL_SCALE_POPUP_STYLES.items()):
            try:
                combo.setStyleSheet(saved['combo_style'])
                combo.setMaxVisibleItems(saved['max_items'])
                view = combo.view()
                view.setStyleSheet(saved['view_style'])
                view.setMinimumWidth(saved['view_min_width'])
            except RuntimeError:
                pass
        _ORIGINAL_SCALE_POPUP_STYLES.clear()
        return
    for host in app.topLevelWidgets():
        combo = getattr(host, '_anno_scale_combo', None)
        if not isinstance(combo, QComboBox):
            continue
        try:
            view = combo.view()
            if combo not in _ORIGINAL_SCALE_POPUP_STYLES:
                _ORIGINAL_SCALE_POPUP_STYLES[combo] = {
                    'combo_style': combo.styleSheet(),
                    'view_style': view.styleSheet(),
                    'view_min_width': view.minimumWidth(),
                    'max_items': combo.maxVisibleItems(),
                }
            combo.setStyleSheet(_LIGHT_SCALE_POPUP_QSS)
            view.setStyleSheet(
                'QListView { background-color: #ffffff; color: #35312E; '
                'border: 1px solid #B8B2AC; outline: none; } '
                'QListView::item { padding: 5px 12px; min-height: 24px; } '
                'QListView::item:selected { background-color: #CFC5BB; '
                'color: #292522; }')
            view.setMinimumWidth(146)
            combo.setMaxVisibleItems(12)
        except RuntimeError:
            pass


def _update_sidebar_handle_style(app, light):
    """Lighten IngeCAD's custom right-sidebar fold handle in light theme."""
    for host in app.topLevelWidgets():
        handle = getattr(host, '_sidebar_handle', None)
        if handle is None:
            continue
        if light:
            if handle not in _ORIGINAL_SIDEBAR_HANDLE_QSS:
                try:
                    _ORIGINAL_SIDEBAR_HANDLE_QSS[handle] = handle.styleSheet()
                except RuntimeError:
                    continue
            try:
                handle.setStyleSheet(
                    'QToolButton#sidebar_handle {'
                    ' background: #DEDAD6;'
                    ' border: 1px solid #B8B2AC;'
                    ' border-radius: 4px;'
                    ' color: #4B4540;'
                    ' }'
                    'QToolButton#sidebar_handle:hover {'
                    ' background: #BDB3A8;'
                    ' border-color: #9B9189;'
                    ' }'
                    'QToolButton#sidebar_handle:pressed {'
                    ' background: #BDB3A8;'
                    ' border-color: #9B9189;'
                    ' }'
                )
            except RuntimeError:
                pass
        else:
            original = _ORIGINAL_SIDEBAR_HANDLE_QSS.get(handle)
            if original is None:
                continue
            try:
                handle.setStyleSheet(original)
            except RuntimeError:
                pass
    if not light:
        _ORIGINAL_SIDEBAR_HANDLE_QSS.clear()


def _update_dock_styles(app, theme, QDockWidget):
    # Avoid keeping Qt objects alive solely for the theme manager: store
    # originals by object and discard references on dark-mode restoration.
    global _DOCK_STYLES
    if theme == 'oscuro':
        for dock, original in list(_DOCK_STYLES.items()):
            try:
                dock.setStyleSheet(original)
            except RuntimeError:  # Dock was deleted while the theme was active
                pass
        _DOCK_STYLES.clear()
        return
    for dock in app.allWidgets():
        if not isinstance(dock, QDockWidget):
            continue
        if dock.objectName() == 'biblioteca_bloques_dxf_dock':
            continue  # Own reversible, scoped style; do not paint it twice.
        if dock not in _DOCK_STYLES:
            _DOCK_STYLES[dock] = dock.styleSheet()
        dock.setStyleSheet(_DOCK_STYLES[dock] + '\n' + _LIGHT_DOCK_QSS)


# The dimensions here match MainWindow._TAB_STYLE and _build_mode_toggles.
# Only the colours are changed; do not alter the width, spacing or geometry.
_LIGHT_LAYOUT_BUTTON_QSS = """
QToolButton { border: 1px solid #B8B2AC; border-bottom: none;
    padding: 1px 10px; color: #4B4540; font-size: 11px;
    background: #E2E0DE; }
QToolButton:hover { color: #4B4540; background: #D4CDC6;
    border-color: #9B9189; }
QToolButton:checked { color: #292522; background: #CFC5BB;
    border-color: #9B9189; font-weight: bold; }
"""
_LIGHT_STATUS_BUTTON_QSS = """
QToolButton { border: 1px solid transparent; padding: 1px 7px;
    color: #4B4540; font-size: 11px; font-weight: bold;
    background: #E2E0DE; }
QToolButton:hover { border-color: #9B9189; background: #D4CDC6; }
QToolButton:checked { color: #292522; background: #CFC5BB;
    border-color: #9B9189; border-radius: 2px; }
"""
_LIGHT_STATUS_CUSTOMIZE_QSS = """
QToolButton { color: #4B4540; font-size: 17px; font-weight: bold;
    padding: 0px 8px; border: 1px solid #B8B2AC; border-radius: 3px;
    background: #E8E5E2; }
QToolButton:hover { background: #D4CDC6; border-color: #9B9189; }
QToolButton:pressed { background: #CFC5BB; }
"""


def _update_bottom_status_buttons(app, light):
    """Theme only IngeCAD's built-in bottom buttons, preserving the layout.

    The host creates these widgets with their own dark stylesheet, so the
    QApplication palette cannot change them. It can also recreate the layout
    buttons whenever a layout is switched/added: wrap that one refresh method
    to style newly created buttons after they exist.
    """
    from PySide6.QtWidgets import QWidget, QToolButton

    if not light:
        for button, original in list(_ORIGINAL_BOTTOM_BUTTON_STYLES.items()):
            try:
                button.setStyleSheet(original)
            except RuntimeError:
                pass
        _ORIGINAL_BOTTOM_BUTTON_STYLES.clear()
        return

    def apply_style(button, qss):
        if not isinstance(button, QToolButton):
            return
        if button not in _ORIGINAL_BOTTOM_BUTTON_STYLES:
            _ORIGINAL_BOTTOM_BUTTON_STYLES[button] = button.styleSheet()
        if button.styleSheet() != qss:
            button.setStyleSheet(qss)

    for host in app.topLevelWidgets():
        if not isinstance(host, QWidget):
            continue
        layout_host = getattr(host, '_layout_tab_host', None)
        if layout_host is None:
            continue
        # The host builds these tabs from QToolButtons under this one parent.
        for button in layout_host.findChildren(QToolButton):
            apply_style(button, _LIGHT_LAYOUT_BUTTON_QSS)

        status_buttons = list(getattr(host, '_mode_buttons', {}).values())
        status_buttons.extend((getattr(host, '_space_btn', None),
                               getattr(host, '_osnap_arrow', None),
                               getattr(host, '_pick_filter_btn', None),
                               getattr(host, '_anno_visible_btn', None),
                               getattr(host, '_anno_auto_btn', None),
                               getattr(host, '_anno_add_btn', None),
                               getattr(host, '_statusbar_custom_btn', None)))
        for button in status_buttons:
            apply_style(button, (_LIGHT_STATUS_CUSTOMIZE_QSS if button is
                        getattr(host, '_statusbar_custom_btn', None)
                        else _LIGHT_STATUS_BUTTON_QSS))

        # A later document switch rebuilds all layout buttons. The method
        # wrapper is installed once, leaves geometry and events unchanged,
        # and only does work while the light theme is active.
        if host not in _ORIGINAL_LAYOUT_REFRESH:
            refresh = getattr(host, '_refresh_layout_tabs', None)
            if callable(refresh):
                _ORIGINAL_LAYOUT_REFRESH[host] = refresh

                def themed_refresh(*args, _host=host, _refresh=refresh, **kwargs):
                    result = _refresh(*args, **kwargs)
                    if _APPLIED == 'claro':
                        _update_bottom_status_buttons(app, True)
                    return result

                host._refresh_layout_tabs = themed_refresh


def set_interface_theme(theme: str) -> bool:
    """Apply a light widget UI, or restore IngeCAD's original dark theme."""
    global _ORIGINAL, _APPLIED
    if theme not in ('claro', 'oscuro'):
        raise ValueError('Tema desconocido')
    QSettings, QColor, QPalette, QApplication, QDockWidget = _qt()
    app = QApplication.instance()
    if app is None:
        return False
    if host_theme.host() is not None:
        host_theme.show(theme == 'claro')
        return True
    if _ORIGINAL is None:
        _ORIGINAL = (QPalette(app.palette()), app.styleSheet())
    if theme == 'claro':
        palette = QPalette(_ORIGINAL[0])
        for role, color in (
            (QPalette.Window, '#E2E0DE'),
            (QPalette.WindowText, '#35312E'),
            (QPalette.Base, '#ffffff'),
            (QPalette.AlternateBase, '#E2E0DE'),
            (QPalette.Text, '#35312E'),
            (QPalette.Button, '#E2E0DE'),
            (QPalette.ButtonText, '#35312E'),
            (QPalette.Highlight, '#CFC5BB'),
            (QPalette.HighlightedText, '#292522'),
            (QPalette.ToolTipBase, '#ffffff'),
            (QPalette.ToolTipText, '#35312E'),
        ):
            palette.setColor(role, QColor(color))
        app.setPalette(palette)
        app.setStyleSheet(_ORIGINAL[1] + '\n' + _LIGHT_QSS)
        _update_dock_styles(app, theme, QDockWidget)
        _apply_local_styles(app, True, QDockWidget)
        _update_tab_bars(app, True)
        _update_native_file_tabs(app, True)
        _update_bottom_status_buttons(app, True)
        _update_command_line_widgets(app, True)
        _update_sidebar_handle_style(app, True)
        _update_scale_popup_style(app, True)
        _update_toolbar_icons(app, True)
        _update_menu_icons(app, True)
    else:
        _update_menu_icons(app, False)
        _update_toolbar_icons(app, False)
        _update_bottom_status_buttons(app, False)
        _update_command_line_widgets(app, False)
        _update_sidebar_handle_style(app, False)
        _update_scale_popup_style(app, False)
        _update_tab_bars(app, False)
        _update_native_file_tabs(app, False)
        _apply_local_styles(app, False, QDockWidget)
        _update_dock_styles(app, theme, QDockWidget)
        app.setStyleSheet(_ORIGINAL[1])
        app.setPalette(_ORIGINAL[0])
    _APPLIED = theme
    _refresh_library_panels_if_loaded(theme == 'claro')
    _watch_linetype_dialogs(app, theme == 'claro')
    QSettings().setValue(_SETTING, theme)
    return True


def refresh_light_canvas(host):
    """Regenerate the canvas after startup has installed the light Qt palette.

    IngeCAD reads its canvas background while building the drawing view. A
    later REGEN correctly picks up the saved light background; do that once
    after Qt has completed the current document-open event, not synchronously
    in the plugin hook (where the view may still be under construction).
    """
    if host is None or _APPLIED != 'claro':
        return
    try:
        from PySide6.QtCore import QTimer
    except ImportError:
        return

    # Discard outdated callbacks if the user selects dark mode before the
    # deferred update fires. Do not mutate drawing entities or preferences.
    def refresh():
        if _APPLIED != 'claro':
            return
        try:
            regenerate = getattr(host, 'regen_in_memory', None)
            if callable(regenerate):
                regenerate()
            else:
                view = getattr(host, 'view', None)
                if view is not None:
                    view.viewport().update()
        except RuntimeError:
            # The window may have closed while the callback was queued.
            pass

    QTimer.singleShot(150, refresh)


def restore_saved_interface_theme():
    """Reapply a saved light choice, including docks created after startup."""
    QSettings, _QColor, _QPalette, QApplication, QDockWidget = _qt()
    saved = QSettings().value(_SETTING, 'oscuro')
    if host_theme.host() is not None:
        if saved == 'claro':  # chosen before the host had themes: once
            host_theme.show(True)
            QSettings().setValue(_SETTING, 'oscuro')
        saved = 'oscuro'
    if saved != 'claro':
        app = QApplication.instance()
        if app is not None:
            _update_toolbar_icons(app, False)
    if saved == 'claro':
        if _APPLIED != 'claro':
            set_interface_theme('claro')
        else:
            app = QApplication.instance()
            if app is not None:
                _update_dock_styles(app, 'claro', QDockWidget)
                _apply_local_styles(app, True, QDockWidget)
                _update_tab_bars(app, True)
                _update_native_file_tabs(app, True)
                _update_bottom_status_buttons(app, True)
                _update_command_line_widgets(app, True)
                _update_sidebar_handle_style(app, True)
                _update_scale_popup_style(app, True)
                _update_toolbar_icons(app, True)
                _update_menu_icons(app, True)
                _watch_linetype_dialogs(app, True)
                _refresh_library_panels_if_loaded(True)


def light_theme_command(ctx, *args):
    if set_interface_theme('claro'):
        refresh_light_canvas(getattr(ctx, 'host', None))
        ctx.echo('Interfaz de usuario: tema claro activado.')
    else:
        ctx.echo('No se ha podido cambiar el tema: interfaz Qt no disponible.')


def dark_theme_command(ctx, *args):
    if set_interface_theme('oscuro'):
        ctx.echo('Interfaz de usuario: tema oscuro activado.')
    else:
        ctx.echo('No se ha podido cambiar el tema: interfaz Qt no disponible.')
