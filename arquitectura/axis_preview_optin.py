# SPDX-License-Identifier: GPL-3.0-or-later
"""Reversible automatic live-grip preview for axis walls.

The overlay is *never* installed at module import.  Plugin callbacks wait
until a viewport exists, just like the proven native MOVE/ERASE integration.
ARCHGRIPPREVIEWOFF opts out until the user explicitly enables it again.
"""
from __future__ import annotations
from .textos import _t

_AUTO_DISABLED = False


def _install(ctx):
    from . import AXIS_GRIP_HANDLER
    from .axis_preview_overlay import install_axis_preview_overlay
    host = getattr(ctx, 'host', None)
    try:
        return install_axis_preview_overlay(host, AXIS_GRIP_HANDLER)
    except (AttributeError, RuntimeError, TypeError, ValueError) as exc:
        # A transient/closed Qt viewport must not block opening a drawing.
        return None


def auto_enable_axis_grip_preview(ctx):
    """Called by plugin lifecycle only; retry when the viewport is ready."""
    if _AUTO_DISABLED:
        return False
    return _install(ctx) is not None


def enable_axis_grip_preview(ctx):
    global _AUTO_DISABLED
    _AUTO_DISABLED = False
    if _install(ctx) is None:
        ctx.echo(_t('Vista previa no disponible: abre un dibujo en el visor de IngeCAD.'))
        return False
    ctx.echo(_t('Vista previa de agarres activada. ARCHGRIPPREVIEWOFF para desactivarla.'))
    return True


def disable_axis_grip_preview(ctx):
    global _AUTO_DISABLED
    _AUTO_DISABLED = True
    from .axis_preview_overlay import uninstall_axis_preview_overlay
    uninstall_axis_preview_overlay()
    ctx.echo(_t('Vista previa de agarres desactivada. Los agarres siguen funcionando.'))
    return True
