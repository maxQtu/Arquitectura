# SPDX-License-Identifier: GPL-3.0-or-later
"""Zoom extents utility for Architecture."""
from __future__ import annotations

from ezdxf import bbox
from tools.base import Tool

from core.i18n import tr


class ZoomExtentsTool(Tool):
    """Fit the current drawing space to all visible finite geometry."""

    modifies_selection = False

    def start(self):
        self.name = "ARCHZOOMEXTENTS"
        document = getattr(self.ctx, "document", None)
        if document is None:
            self.ctx.echo(tr("Open a drawing first."))
            self.ctx.finish()
            return
        try:
            space = document.current_space()
            # Exclude finite legacy Architecture guides as well as native
            # infinite construction lines when there is a plan.
            from .helplines import is_help_layer
            finite = [e for e in space if e.dxftype() not in ("XLINE", "RAY")
                      and not (e.dxftype() == "LINE"
                               and is_help_layer(e.dxf.get("layer", "0")))]
            ext = bbox.extents(finite)
            anchors_only = False
            if not ext.has_data:
                # If only guides exist, frame their anchors rather than
                # their artificial length. ezdxf ignores XLINE/RAY in a bbox.
                from ezdxf.math import BoundingBox
                anchors = []
                for entity in space:
                    if entity.dxftype() in ("XLINE", "RAY"):
                        anchors.append(entity.dxf.start)
                    elif (entity.dxftype() == "LINE" and
                          is_help_layer(entity.dxf.get("layer", "0"))):
                        anchors.append((entity.dxf.start + entity.dxf.end) * 0.5)
                if anchors:
                    ext = BoundingBox(anchors)
                    anchors_only = True
            if not ext.has_data:
                self.ctx.echo(tr("There is no geometry to zoom to."))
                self.ctx.finish()
                return
            min_x, min_y = float(ext.extmin.x), float(ext.extmin.y)
            max_x, max_y = float(ext.extmax.x), float(ext.extmax.y)
            host = getattr(self.ctx, "host", None)
            viewport = getattr(host, "viewport", None)
            view = getattr(viewport, "view", None)
            if view is None or not hasattr(view, "zoom_extents"):
                raise ValueError("The current view does not support Zoom Extents.")
            if anchors_only and min_x == max_x and min_y == max_y:
                # One construction anchor has no width or height; preserve
                # the user's scale instead of zooming to the maximum.
                view.cx, view.cy = min_x, min_y
            else:
                view.zoom_extents(min_x, min_y, max_x, max_y)
            if hasattr(viewport, "update"):
                viewport.update()
        except Exception as exc:
            self.ctx.echo(tr(str(exc)))
        self.ctx.finish()


def install_zoom_extents_shortcut(host) -> None:
    """Run native Zoom Extents without interrupting the current command."""
    if host is None or getattr(host, "_arquitectura_zoom_extents_shortcut", None) is not None:
        return
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QKeySequence, QShortcut

    def zoom_extents():
        if host.document is not None and host.plugins.is_active("arquitectura"):
            host._cmd_zoom("E")

    shortcut = QShortcut(QKeySequence("Alt+F"), host)
    shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
    shortcut.setProperty("architecture_command", "ARCHZOOMEXTENTS")
    shortcut.setAutoRepeat(False)
    shortcut.activated.connect(zoom_extents)
    host._arquitectura_zoom_extents_shortcut = shortcut
