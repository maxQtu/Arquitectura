# SPDX-License-Identifier: GPL-3.0-or-later
"""Collapse Architecture carpentry actions into four Qt drop-down buttons."""
from __future__ import annotations

from pathlib import Path


def install_carpentry_dropdowns(host) -> None:
    """Group door/window toolbar actions into four compact flyouts.

    The public plug-in toolbar API currently exposes ordinary actions only.
    Reusing those native QActions preserves command dispatch, translations and
    enable state while replacing the long row of carpentry icons by the four
    groups requested by the Architecture workflow.
    """
    if host is None or getattr(host, "_arquitectura_carpentry_dropdowns", None) is not None:
        return
    try:
        from PySide6.QtCore import QTimer
        from PySide6.QtGui import QIcon
        from PySide6.QtWidgets import QMenu, QToolButton
        from core.i18n import tr
    except ImportError:
        return

    groups = (
        ("Exterior doors", "door_group_exterior.svg", (
            "Exterior door",
            "Entrance door with fixed sidelight",
            "Sectional garage door",
            "Exterior sliding door",
        )),
        ("Interior doors", "door_group_interior.svg", (
            "Interior door",
            "Double interior door",
            "Single-leaf sliding door",
            "Double-leaf sliding door",
            "Wardrobe door",
            "Elevator door",
            "Glazed interior door",
            "Glazed double interior door",
        )),
        ("Windows", "window_group.svg", (
            "One-leaf window",
            "Two-leaf sliding window",
            "Two-leaf casement window",
            "Corner window - two fixed",
            "Corner window - fixed and sliding",
            "Corner window - two sliding",
        )),
        ("Full-height windows", "window_floor_group.svg", (
            "One-leaf full-height window",
            "Two-leaf sliding full-height window",
            "Three-leaf sliding full-height window",
            "Two-leaf casement full-height window",
            "Storefront window",
            "Corner full-height window - two fixed",
            "Corner full-height window - fixed and sliding",
            "Corner full-height window - two sliding",
        )),
    )

    def build():
        if getattr(host, "_arquitectura_carpentry_dropdowns", None) is not None:
            return
        toolbar = host.plugin_toolbar("arquitectura", "carpinterias")
        if toolbar is None:
            return

        all_actions = list(toolbar.actions())
        by_text = {action.text().replace("&", ""): action for action in all_actions
                   if not action.isSeparator()}
        resolved = []
        carpentry_actions = []
        for title, icon_name, labels in groups:
            actions = []
            for label in labels:
                action = by_text.get(tr(label).replace("&", ""))
                if action is None:
                    return
                actions.append(action)
                carpentry_actions.append(action)
            resolved.append((title, icon_name, actions))

        indices = [all_actions.index(action) for action in carpentry_actions]
        first_index, last_index = min(indices), max(indices)
        # Remove only separators that sat between the old door/window actions;
        # the outer separators before walls/pillars remain untouched.
        internal_separators = [action for i, action in enumerate(all_actions)
                               if first_index <= i <= last_index and action.isSeparator()]
        for action in carpentry_actions + internal_separators:
            toolbar.removeAction(action)

        surviving = toolbar.actions()
        insert_before = surviving[first_index] if first_index < len(surviving) else None
        records = []
        icon_dir = Path(__file__).parent / "icons"
        for title, icon_name, actions in resolved:
            menu = QMenu(toolbar)
            for action in actions:
                menu.addAction(action)
            button = QToolButton(toolbar)
            button.setIconSize(toolbar.iconSize())
            button.setObjectName("arquitectura_" + title.lower().replace(" ", "_"))
            button.setPopupMode(QToolButton.InstantPopup)
            button.setMenu(menu)
            button.setIcon(QIcon(str(icon_dir / icon_name)))
            button.setToolTip(tr(title))
            button.setAccessibleName(tr(title))
            button.setAutoRaise(True)
            widget_action = (toolbar.insertWidget(insert_before, button)
                             if insert_before is not None else toolbar.addWidget(button))
            records.append((button, menu, widget_action, tuple(actions)))

        from .interface_theme import refresh_toolbar_icons
        refresh_toolbar_icons(toolbar)
        host._arquitectura_carpentry_dropdowns = (toolbar, tuple(records))
        try:
            toolbar.destroyed.connect(
                lambda *_: setattr(host, "_arquitectura_carpentry_dropdowns", None))
        except Exception:
            pass

    QTimer.singleShot(0, build)
