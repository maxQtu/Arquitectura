# SPDX-License-Identifier: GPL-3.0-or-later
"""IngeCAD's own interface themes, when the host has them.

From the version that brings light, dark and colour schemes, the host dresses
every window, dock and toolbar. Arquitectura then asks the host instead of
painting over it. On older versions host() is None and nothing changes.
"""
from __future__ import annotations


def host():
    """The host's theme module, or None where it has no themes."""
    try:
        from views import theme
    except ImportError:
        return None
    needed = ('choose', 'file_icon', 'themed_icon', 'is_dark')
    return theme if all(hasattr(theme, name) for name in needed) else None


def icon(path):
    """An icon file, readable on the theme in use and following its changes."""
    theme = host()
    if theme is not None:
        return theme.file_icon(path)
    from PySide6.QtGui import QIcon
    return QIcon(str(path))


def show(light: bool) -> None:
    """Light or dark, keeping the scheme the user chose if it already is."""
    theme = host()
    if theme.is_dark() == bool(light):
        theme.choose(theme.LIGHT if light else theme.DARK)
