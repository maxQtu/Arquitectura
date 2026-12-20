# SPDX-License-Identifier: GPL-3.0-or-later
"""``_t``: traduce un texto de la interfaz al idioma de IngeCAD.

Los textos se escriben en español en el código; ``i18n/en/ui.json`` lleva el
inglés (y quien no tenga paquete ve el español). Sin IngeCAD, en los tests,
devuelve el texto tal cual.

``_t("Muro de {a0:.2f} m", a0=grosor)`` y no ``_t(f"...")``: la clave del
catálogo es la frase con los huecos, no la frase ya rellena.
"""
from __future__ import annotations

try:
    from core.i18n import tr as _tr
except ImportError:
    _tr = None
if isinstance(_tr, type):           # el sustituto de los tests, no IngeCAD
    _tr = None


def _t(text, **values):
    if not isinstance(text, str):
        return text
    if _tr is not None:
        return _tr(text, **values)
    return text.format(**values) if values else text
