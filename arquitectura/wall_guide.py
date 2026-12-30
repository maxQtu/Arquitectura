# SPDX-License-Identifier: GPL-3.0-or-later
"""Transient left/right guide shown while editing a smart wall's width.

The guide is a transparent Qt overlay on the host viewport, like the grip
preview: it never creates DXF entities and disappears when the properties
dialog closes.  Left/right follow the axis direction (start -> end; for a
curved wall, the CCW travel, so left is the inner face and right the
outer).  The face chosen to stay fixed is drawn dashed in ACI 9 grey,
with I/D marks outside each face and an arrow showing the axis sense.
"""
from __future__ import annotations

import math

GUIDE_GREY = (128, 128, 128)  # ACI 9


def _arc_points(wall, radius, count=24):
    return [tuple((wall.center[0] + radius * math.cos(math.radians(
                        wall.start_angle + wall.sweep * i / count)),
                    wall.center[1] + radius * math.sin(math.radians(
                        wall.start_angle + wall.sweep * i / count))))
            for i in range(count + 1)]


def guide_geometry(wall, align='center'):
    """Segments and labels for the guide, in drawing coordinates.

    Returns ``(fixed, other, arrow, labels)``: ``fixed`` is the polyline
    of the face that stays put (the axis for Centro), ``other`` the two
    remaining reference polylines, ``arrow`` the axis-sense arrowhead
    segments and ``labels`` ``(point, 'I'|'D')`` outside each face.
    """
    from .axis_walls import CurvedAxisWall

    if isinstance(wall, CurvedAxisWall):
        inner = _arc_points(wall, wall.radius - wall.thickness / 2)
        outer = _arc_points(wall, wall.radius + wall.thickness / 2)
        axis = _arc_points(wall, wall.radius)
        left, right = inner, outer
        mid = math.radians(wall.start_angle + wall.sweep / 2)
        radial = (math.cos(mid), math.sin(mid))
        tangent = (-radial[1], radial[0])
        centre = (wall.center[0] + wall.radius * radial[0],
                  wall.center[1] + wall.radius * radial[1])
        # Left is towards the centre, right away from it.
        label_i = (centre[0] - radial[0] * (wall.thickness / 2 + wall.thickness * .6),
                   centre[1] - radial[1] * (wall.thickness / 2 + wall.thickness * .6))
        label_d = (centre[0] + radial[0] * (wall.thickness / 2 + wall.thickness * .6),
                   centre[1] + radial[1] * (wall.thickness / 2 + wall.thickness * .6))
    else:
        q = wall.quad()
        right = [q[0], q[1]]
        left = [q[3], q[2]]
        axis = [wall.start, wall.end]
        length = math.dist(wall.start, wall.end)
        u = ((wall.end[0] - wall.start[0]) / length,
             (wall.end[1] - wall.start[1]) / length)
        tangent = u
        left_normal = (-u[1], u[0])
        centre = ((wall.start[0] + wall.end[0]) / 2,
                  (wall.start[1] + wall.end[1]) / 2)
        offset = wall.thickness / 2 + wall.thickness * .6
        label_i = (centre[0] + left_normal[0] * offset,
                   centre[1] + left_normal[1] * offset)
        label_d = (centre[0] - left_normal[0] * offset,
                   centre[1] - left_normal[1] * offset)
    fixed = {'left': left, 'right': right}.get(align, axis)
    other = [line for line in (left, right, axis) if line is not fixed]
    # Arrowhead on the axis at its midpoint, pointing start -> end.
    size = max(wall.thickness * .8, 1e-9)
    tip = (centre[0] + tangent[0] * size, centre[1] + tangent[1] * size)
    back = (centre[0] - tangent[0] * size, centre[1] - tangent[1] * size)
    normal = (-tangent[1], tangent[0])
    arrow = [[tip,
              (centre[0] + normal[0] * size * .45,
               centre[1] + normal[1] * size * .45)],
             [tip,
              (centre[0] - normal[0] * size * .45,
               centre[1] - normal[1] * size * .45)],
             [back, tip]]
    labels = [(label_i, 'I'), (label_d, 'D')]
    return fixed, other, arrow, labels


def show_wall_guide(host, wall, align='center'):
    """Overlay the guide on the host viewport; None if unavailable.

    The returned overlay has ``update_align(align)`` and ``dispose()``.
    """
    try:
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QColor, QFont, QPainter, QPen
        from PySide6.QtWidgets import QWidget
    except ImportError:
        return None
    viewport = getattr(host, 'viewport', None)
    if not isinstance(viewport, QWidget) or not hasattr(viewport, 'view'):
        return None

    class WallGuideOverlay(QWidget):
        def __init__(self, target):
            super().__init__(target)
            self.target = target
            self.align = align
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.setGeometry(target.rect())
            target.installEventFilter(self)
            self.raise_()
            self.show()
            self.update()

        def update_align(self, value):
            self.align = value
            self.raise_()
            self.show()
            self.update()

        def dispose(self):
            try:
                self.target.removeEventFilter(self)
            except RuntimeError:
                pass
            self.hide()
            self.setParent(None)
            self.deleteLater()

        def eventFilter(self, watched, event):
            if watched is self.target and event.type() == QEvent.Type.Resize:
                self.setGeometry(self.target.rect())
            return False

        def _draw_polyline(self, painter, points):
            screen = [self.target.view.world_to_screen(*point)
                      for point in points]
            for a, b in zip(screen, screen[1:]):
                painter.drawLine(round(a[0]), round(a[1]),
                                 round(b[0]), round(b[1]))

        def paintEvent(self, event):
            fixed, other, arrow, labels = guide_geometry(wall, self.align)
            painter = QPainter(self)
            try:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                painter.setPen(QPen(QColor(*GUIDE_GREY, 160), 1,
                                    Qt.PenStyle.DashLine))
                for line in other:
                    self._draw_polyline(painter, line)
                painter.setPen(QPen(QColor(*GUIDE_GREY, 255), 3,
                                    Qt.PenStyle.DashLine))
                self._draw_polyline(painter, fixed)
                painter.setPen(QPen(QColor(*GUIDE_GREY, 255), 2))
                for line in arrow:
                    self._draw_polyline(painter, line)
                font = QFont()
                font.setBold(True)
                font.setPointSize(14)
                painter.setFont(font)
                for point, text in labels:
                    x, y = self.target.view.world_to_screen(*point)
                    painter.drawText(round(x) - 5, round(y) + 5, text)
            finally:
                painter.end()

    return WallGuideOverlay(viewport)
