# SPDX-License-Identifier: GPL-3.0-or-later
"""Window shutter metadata and controls."""

HEIGHT_M = .25


def validate_shutter(value, kind):
    if type(value) is not bool or (value and kind != 'window'):
        raise ValueError('La persiana solo se puede activar en ventanas y ventanales.')
    return value


def shutter_checkbox(parent, checked=False):
    from PySide6.QtWidgets import QCheckBox

    shutter = QCheckBox('Incluir cajón de persiana de 25 cm en la memoria', parent)
    shutter.setObjectName('windowShutter')
    shutter.setChecked(checked)
    font = shutter.font()
    if 0 < font.pointSizeF() < 11:
        font.setPointSizeF(11.)
        shutter.setFont(font)
    shutter.setMinimumHeight(32)
    return shutter
