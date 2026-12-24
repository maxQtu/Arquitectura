# SPDX-License-Identifier: GPL-3.0-or-later
"""Where the plugin keeps its settings and where its file dialogs start."""
from __future__ import annotations

from pathlib import Path


def config_dir() -> Path:
    """IngeCAD's settings folder (``%APPDATA%\\IngeCAD`` on Windows,
    ``~/.config/IngeCAD`` on Linux). A catalog saved by an older version in
    ``~/.config/IngeCAD`` is still found there (see :func:`config_file`)."""
    try:
        from core.paths import user_config_dir
        return Path(user_config_dir())
    except ImportError:
        return Path.home() / '.config' / 'IngeCAD'


def config_file(name: str) -> Path:
    """The settings file ``name``; the old location while it holds one."""
    new = config_dir() / name
    old = Path.home() / '.config' / 'IngeCAD' / name
    return old if old != new and old.is_file() and not new.exists() else new


def start_path(host, name: str = '') -> str:
    """An absolute start for a file dialog: next to the open drawing, else
    the home folder. A bare "x.gml" is relative, and inside the Flatpak a
    relative path resolves against /app, which the portal refuses."""
    path = getattr(getattr(host, 'document', None), 'path', None)
    folder = Path(path).parent if path else Path.home()
    return str(folder / name) if name else str(folder)
