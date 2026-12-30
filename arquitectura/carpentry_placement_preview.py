# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only invalid-placement feedback, without relaxing opening validation.

The native viewport draws the ordinary rubber band, then Tool.overlay at the
same resolved point. Only the invalid carpentry uses the extra red role.
"""
from __future__ import annotations

import math
from types import MethodType

INVALID_ROLE = 'arch_carpentry_invalid'
INVALID_RGB = (235, 38, 38)


def jamb_outline(center, u, n, width, thickness):
    """Full-size opening rectangle (also the fallback for malformed styles)."""
    points = [(center[0]+s*u[0]*width/2+t*n[0]*thickness/2,
               center[1]+s*u[1]*width/2+t*n[1]*thickness/2)
              for s,t in ((-1,-1),(1,-1),(1,1),(-1,1))]
    return list(zip(points, points[1:]+points[:1]))


def invalid_axis_symbol(scene, wall_id, point, width, kind, **appearance):
    """Draw at the requested station even when it lies beyond a wall end.

    Use a detached nominal candidate only for symbol generation, never for
    insertion. AxisOpening's invariant (0 < station < 1) stays intact. The
    symbol is translated from that nominal station to the real cursor datum.
    """
    from .axis_walls import AxisWall
    from .axis_scene import AxisOpening, _straight_opening_symbols
    try:
        wall = scene.get(wall_id)
        if not isinstance(wall, AxisWall):
            return []
        width = float(width)
        dx,dy = wall.end[0]-wall.start[0],wall.end[1]-wall.start[1]
        length = math.hypot(dx,dy)
        if not all(map(math.isfinite, (*point[:2], width, length))) or width <= 0 or length <= 0:
            return []
        u = (dx/length,dy/length)
        n = (-u[1],u[0])
        station = (point[0]-wall.start[0])*u[0]+(point[1]-wall.start[1])*u[1]
        center = (wall.start[0]+station*u[0],wall.start[1]+station*u[1])
        outline = jamb_outline(center,u,n,width,wall.thickness)
        try:
            # Keep fixed-dimension custom geometry at its original physical
            # depth even if a different host thickness is what fails validation.
            from dataclasses import replace
            symbol_wall = wall
            if appearance.get('custom_model'):
                from .custom_carpentry import model
                data = model(appearance['custom_model'])
                if not data['resizable']:
                    symbol_wall = replace(wall, thickness=data['depth_m']/scene.metres_per_unit, layers=())
            item = AxisOpening('__preview_only__',wall_id,.5,width,kind,**appearance)
            shift = (center[0]-(wall.start[0]+dx/2),center[1]-(wall.start[1]+dy/2))
            def moved(p):
                return (p[0]+shift[0],p[1]+shift[1])
            result = [(moved(a),moved(b)) for a,b,*_ in _straight_opening_symbols(
                symbol_wall,item,scene.tolerance,scene.metres_per_unit)]
            # Retain exactly the two jambs, not an extra bounding rectangle
            # over an otherwise complete door or window symbol.
            return result+[outline[3][::-1],outline[1]] if result else outline
        except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError):
            return outline
    except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError):
        return []


def line_span_fits(info, center, width):
    """Same strict longitudinal margins as linework._opening_geometry."""
    a,u = info['origin'],info['u']
    station = (center[0]-a[0])*u[0]+(center[1]-a[1])*u[1]
    return (math.isfinite(width) and width > 0 and
            station-width/2 > info['lower']+info['epsilon'] and
            station+width/2 < info['upper']-info['epsilon'])


class OpeningPlacementPreview:
    """Keep the validator's empty result distinct from invalid display strokes."""
    def preview_segments(self, cursor):
        # Every paint, including TAB and stage changes at an unmoved cursor,
        # discards the old invalid glyph before computing the current one.
        self._arch_invalid_opening = ()
        self._arch_preview_cursor = tuple(cursor[:2])
        return self._placement_segments(cursor)

    def _invalid_placement(self, segments):
        self._arch_invalid_opening = tuple(segments)
        return []

    def _axis_placement(self, scene, wall_id, center, width, kind, **appearance):
        from .tools_axis_openings import preview_axis_opening
        normal = preview_axis_opening(scene,wall_id,center,width,kind,**appearance)
        if normal:
            return normal
        return self._invalid_placement(invalid_axis_symbol(scene,wall_id,center,width,kind,**appearance))

    def overlay(self, cursor):
        if getattr(self,'_arch_preview_cursor',None) != tuple(cursor[:2]):
            self.preview_segments(cursor)
        invalid = getattr(self,'_arch_invalid_opening',())
        return {INVALID_ROLE: invalid} if invalid else {}


def install_invalid_preview(host):
    """Add one drawing role to this viewport's normal overlay, not the core.

    Idempotent; original roles and their pens remain completely unchanged.
    Uses the same space transform as IngeCAD's ordinary tool rubber band.
    """
    viewport = getattr(host,'viewport',None)
    if viewport is None:
        return False
    if getattr(viewport,'_arch_invalid_opening_overlay',False):
        return True
    original = getattr(viewport,'_draw_tool_overlay',None)
    if not callable(original) or not callable(getattr(viewport,'_space_to_screen',None)):
        return False
    try:
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QColor, QPen
    except ImportError:
        return False

    def draw(self,painter,overlay,preview_pen):
        original(painter,overlay,preview_pen)
        segments = overlay.get(INVALID_ROLE) or ()
        if not segments:
            return
        painter.save()
        try:
            painter.setPen(QPen(QColor(*INVALID_RGB),2,Qt.PenStyle.SolidLine))
            for a,b in segments:
                painter.drawLine(QPointF(*self._space_to_screen(*a)),
                                 QPointF(*self._space_to_screen(*b)))
        finally:
            painter.restore()

    viewport._draw_tool_overlay = MethodType(draw,viewport)
    viewport._arch_invalid_opening_overlay = True
    return True
