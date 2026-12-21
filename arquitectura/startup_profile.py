# SPDX-License-Identifier: GPL-3.0-or-later
"""First-install layout reconstructed from the user's 2026-12-11 screenshot.

Use stable toolbar identifiers rather than pixel coordinates or opaque Qt
state bytes, so it remains usable on other screen sizes and platforms.
"""
from __future__ import annotations

import json


def plugin_bar(name):
    return ("plugin_arquitectura_toolbar" if name == "arquitectura" else
            f"plugin_arquitectura_{name}_toolbar")


TOP_ROWS = (
    ("standard_toolbar", "props_toolbar", "viewports_toolbar",
     plugin_bar("instalaciones"), plugin_bar("archivos"), plugin_bar("gml_coordenadas")),
    tuple(plugin_bar(name) for name in ("arquitectura", "auxiliares", "utilidades",
                                       "documentacion", "estancias", "mediciones")),
)
LEFT_BARS = tuple(plugin_bar(name) for name in ("estructura", "niveles_vistas", "tramas"))
# The screenshot has Architecture's drawing/annotation tools instead of
# these native bars. Keep native bars available through View/right-click.
NATIVE_HIDDEN = ("draw_toolbar", "modify_toolbar", "dimension_toolbar")
DEFAULT_ORDER = {
    "estructura": ["ARCHWALLCATALOG", "ARCHDOORCATALOG", "ARCHRAILINGCATALOG",
                   "ARCHSTAIRCATALOG", "ARCHROOFCATALOG", "ARCHPILLARCATALOG",
                   "ARCHSLABCATALOG", "ARCHBLOCKLIB"],
}
# All other visible icons retain their existing catalogue order. The removed
# foundation catalogue and References are not present in the current spec.
DEFAULT_HIDDEN = frozenset({
    "archivos/ARCHPLACELIBRARYFILE", "archivos/IMPRIMIRPLUS",
    "auxiliares/ARCHHELPDIVIDE2", "auxiliares/ARCHHELPMULTI",
    "auxiliares/ARCHHELPGROUPS", "auxiliares/ARCHHELPTEMP",
    "estancias/ARCHAREAINCLUDED",
})


def seed_icon_preferences(settings):
    """Set each missing preference independently; an explicit empty is valid."""
    from .toolbar_icons import SETTING, ORDER_SETTING

    if not settings.contains(SETTING):
        settings.setValue(SETTING, sorted(DEFAULT_HIDDEN))
    if not settings.contains(ORDER_SETTING):
        settings.setValue(ORDER_SETTING, json.dumps(DEFAULT_ORDER))


def _visible(settings, name, default):
    raw = settings.value(f"toolbars/{name}", None)
    if raw is None:
        return default
    return str(raw).lower() not in ("false", "0", "no")


def apply_first_run_layout(window, settings, toolbar_type, qt):
    """Arrange only the known bars once; do not touch other plugins or BEDIT.

    Call only if no saved QMainWindow layout exists. A separately saved
    visibility or icon preference takes precedence over this starter profile.
    """
    rows = (TOP_ROWS[0], TOP_ROWS[1] + NATIVE_HIDDEN[1:])
    left = LEFT_BARS + NATIVE_HIDDEN[:1]
    names = (*rows[0], *rows[1], *left)
    bars = {name: window.findChild(toolbar_type, name) for name in names}
    if bars.get(plugin_bar("arquitectura")) is None:
        return False
    for bar in bars.values():
        if bar is not None:
            window.removeToolBarBreak(bar)
            window.removeToolBar(bar)
    for i, row in enumerate(rows):
        present = [name for name in row if bars[name] is not None]
        if i and present:
            window.addToolBarBreak(qt.TopToolBarArea)
        for name in present:
            window.addToolBar(qt.TopToolBarArea, bars[name])
    for name in left:
        if bars[name] is not None:
            window.addToolBar(qt.LeftToolBarArea, bars[name])
    for name, bar in bars.items():
        # IngeCAD's own Draw, Modify and Dimension bars keep whatever the
        # user had: an extension places its bars, it never hides the core's.
        if bar is not None and name not in NATIVE_HIDDEN:
            bar.setVisible(_visible(settings, name, True))
    seed_icon_preferences(settings)
    # The core creates the sidebar on the right, with Layers selected, and
    # the command dock at the bottom. Keep those native placements and the
    # user's separate sidebar visibility/size preferences.
    return True


def initialize_annotation_scale(document):
    """Set model CANNOSCALE for a new built-in-template drawing only.

    IngeCAD's NEW marks its unvisited paper layouts in uninitialized_layouts;
    loaded DXFs (including files opened as templates) do not have that marker.
    An explicit scale or existing geometry must never be replaced. Do not
    alter plot scale, viewport zoom, $DIMSCALE or $LTSCALE, or add undo steps.
    """
    from core import annotative

    if (getattr(document, "path", None) is not None or
            not getattr(document, "uninitialized_layouts", None)):
        return False
    doc = document.doc
    if annotative.current_scale(doc) is not None or len(doc.modelspace()):
        return False
    scale = annotative.standard_scale(doc, "1:50")
    if scale is None:
        return False
    annotative.set_current_scale(doc, scale)
    return True
