# SPDX-License-Identifier: GPL-3.0-or-later
"""White catalog thumbnail area, matching the DXF block library."""

CATALOG_LIST_QSS = """
QListWidget#arch_catalog_thumbnails {
    background: #FFFFFF; color: #35312E;
    border: 1px solid #B8B2AC; border-radius: 3px;
    selection-background-color: #CFC5BB; selection-color: #292522;
}
QListWidget#arch_catalog_thumbnails::item:hover {
    background: #F4F2F0; color: #35312E;
}
QListWidget#arch_catalog_thumbnails::item:selected,
QListWidget#arch_catalog_thumbnails::item:selected:hover {
    background: #CFC5BB; color: #292522;
}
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


def style_catalog_list(widget):
    widget.setObjectName('arch_catalog_thumbnails')
    widget.setStyleSheet(CATALOG_LIST_QSS)


def catalog_tabs(parent, labels, reference_button):
    """Use the same tab height as the catalog's normal action buttons."""
    from PySide6.QtWidgets import QTabBar

    class CatalogTabs(QTabBar):
        def tabSizeHint(self, index):
            size = super().tabSizeHint(index)
            size.setHeight(reference_button.sizeHint().height())
            return size

        def minimumTabSizeHint(self, index):
            size = super().minimumTabSizeHint(index)
            size.setHeight(reference_button.sizeHint().height())
            return size

    tabs = CatalogTabs(parent)
    for label in labels:
        tabs.addTab(label)
    return tabs
