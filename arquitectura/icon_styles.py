# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional monochrome artwork for Arquitectura's command icons."""
from functools import lru_cache
from pathlib import Path


SETTING = 'plugins/arquitectura/icon_style'
ARTWORK = Path(__file__).parent/'icons'


def active_icon_style():
    from PySide6.QtCore import QSettings
    return 'monocromo' if QSettings().value(SETTING,'original')=='monocromo' else 'original'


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


def _set_icon_style(ctx, style):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from .interface_theme import _update_toolbar_icons,active_interface_theme

    app=QApplication.instance()
    if app is None:
        return
    QSettings().setValue(SETTING,style)
    _update_toolbar_icons(app,active_interface_theme()=='claro')
    ctx.echo(f'Interfaz de usuario · Iconos: {style}.')


def original_icons_command(ctx,*args):
    _set_icon_style(ctx,'original')


def monochrome_icons_command(ctx,*args):
    _set_icon_style(ctx,'monocromo')
