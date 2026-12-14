# SPDX-License-Identifier: GPL-3.0-or-later
"""Factory commands and physical dimensions for the supplied exterior models."""

DOORS={
    'ARCHDOOREXTERIORLAV':'entrance_lav',
    'ARCHDOOREXTERIORCOM':'entrance_com',
    'ARCHDOOREXTERIORLAVB1':'entrance_lav_b1',
    'ARCHDOOREXTERIORLAVB2':'entrance_lav_b2',
}
WINDOW='ARCHWINDOWSLIDINGMONTANTE'
WINDOW_STYLE='sliding_montante'
VANO_COMMAND='ARCHWINDOWVANO'
VANO_STYLE='vano'
VANO_PLAN_COLOR=9
COMMANDS=(*DOORS,WINDOW)
SIDE_WINDOWS=('entrance_lav_b1','entrance_lav_b2')
CARPENTRY_ACI=153
DOOR_MODULE_M=.95
DOOR_LEAF_M=.83
SIDE_SILL_M=1.10
MONTANTE_M=.30


def side_window(info):
    style=info.get('door_style')
    if style in SIDE_WINDOWS:
        return WINDOW_STYLE if style==SIDE_WINDOWS[1] else 'casement_single'
    return None


def apertures(info,left,right,low,high,metres,*,reversed_axis=False,along=1.):
    """One aperture, or the door and adjoining raised window."""
    if not side_window(info):
        return ((left,right,low,high),)
    split=min(right-left,DOOR_MODULE_M*metres*along)
    sill=min(high,low+SIDE_SILL_M*metres)
    mirror=(info.get('handing')=='right')!=reversed_axis
    if mirror:
        return ((right-split,right,low,high),(left,right-split,sill,high))
    return ((left,left+split,low,high),(left+split,right,sill,high))
