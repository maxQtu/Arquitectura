# SPDX-License-Identifier: GPL-3.0-or-later
"""Physical vertical dimensions of carpentry, independent of drawing units."""
import math


def default_levels(command='', style='', *, kind=None):
    """Historical elevation defaults, including pre-dev113 drawings."""
    if kind == 'door' or str(command).startswith('ARCHDOOR'):
        return 0.0, 2.20
    from .carpentry_models import WINDOW, WINDOW_STYLE
    if command==WINDOW or style==WINDOW_STYLE:
        return 1.10, 1.40
    style = str(style).lower()
    full = str(command).startswith('ARCHWINDOWFLOOR') or command == 'ARCHWINDOWSTOREFRONT' or 'floor' in style or style == 'storefront'
    return (0.0, 2.20) if full else (1.10, 1.10)


def validate_levels(sill_m, height_m):
    """Either both absent (legacy) or a valid pair of physical metres."""
    if sill_m is None and height_m is None:
        return None, None
    try:
        if isinstance(sill_m, bool) or isinstance(height_m, bool):
            raise ValueError
        sill, height = float(sill_m), float(height_m)
        if not (math.isfinite(sill) and math.isfinite(height) and 0 <= sill <= 30 and .01 <= height <= 30):
            raise ValueError
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError('Altura desde suelo: 0 a 30 m; altura de carpintería: 0,01 a 30 m.') from exc
    return sill, height


def resolved_levels(sill_m=None, height_m=None, *, command='', style='', kind=None):
    pair = validate_levels(sill_m, height_m)
    return default_levels(command, style, kind=kind) if pair == (None, None) else pair


def level_metadata(sill_m=None, height_m=None):
    sill, height = validate_levels(sill_m, height_m)
    return {} if sill is None else {'sill_m': sill, 'height_m': height}
