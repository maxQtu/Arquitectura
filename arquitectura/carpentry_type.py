# SPDX-License-Identifier: GPL-3.0-or-later
"""Names of catalogue types saved with individual door and window inserts."""
import unicodedata


def type_name(value):
    if not isinstance(value, str):
        raise ValueError('Introduce un nombre de tipo válido.')
    name = unicodedata.normalize('NFC', value.strip())
    if len(name) > 120 or any(not char.isprintable() for char in name):
        raise ValueError('El nombre del tipo admite hasta 120 caracteres en una sola línea.')
    return name
