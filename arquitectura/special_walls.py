# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared drawing rules for special wall types."""

SHUNT_LAYER = 'ARQ-SHUNT'


def is_shunt(wall):
    return wall.layer.upper()==SHUNT_LAYER


def shunt_levels(wall, base, top, metres_per_unit=1.):
    """Five lines descending from the wall head, within its actual height."""
    if is_shunt(wall):
        return tuple(top-i*.10/metres_per_unit for i in range(1,6)
                     if top-i*.10/metres_per_unit>base+1e-7/metres_per_unit)
    return ()
