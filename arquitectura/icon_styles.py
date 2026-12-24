# SPDX-License-Identifier: GPL-3.0-or-later
"""Icon artwork helpers. IngeCAD owns theme, size and icon appearance."""
from functools import lru_cache
from pathlib import Path


SETTING = 'plugins/arquitectura/icon_style'
ARTWORK = Path(__file__).parent/'icons'


def active_icon_style():
    # The monochrome/original choice was retired: IngeCAD's themes adapt
    # the original artwork, and any saved value is ignored.
    return 'original'


@lru_cache(maxsize=1)
def toolbar_artwork():
    from core.plugins import SEPARATOR
    from . import PLUGIN
    from .toolbar_icons import GROUPS

    paths = {item.key or item.command: item.icon
             for items in (PLUGIN.toolbar,*(bar.items for bar in PLUGIN.toolbars))
             for item in items if item!=SEPARATOR and item.icon}
    paths.update((key,ARTWORK/icon) for key,_,icon,_ in GROUPS)
    return paths


@lru_cache(maxsize=512)
def _monochrome_icon(name,pixels,light):
    from PySide6.QtGui import QColor,QIcon,QPainter

    icon=QIcon(str(ARTWORK/'monocromo'/name))
    if not light or icon.isNull():
        return icon
    image=icon.pixmap(pixels,pixels)
    painter=QPainter(image)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(image.rect(),QColor('#646464'))
    painter.end()
    return QIcon(image)


def monochrome_icon(path,size,light):
    if path is None:
        return None
    from .host_theme import host

    name,pixels=Path(path).name,max(size.width(),size.height())
    theme=host()
    if theme is not None:
        icon=theme.themed_icon(('arquitectura-mono',name,pixels),
                               lambda:_monochrome_icon(name,pixels,not theme.is_dark()))
    else:
        icon=_monochrome_icon(name,pixels,light)
    return None if icon.isNull() else icon


