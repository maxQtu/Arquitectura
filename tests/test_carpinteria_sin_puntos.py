# SPDX-License-Identifier: GPL-3.0-or-later
"""Selecting carpentry must not show the host wall's three green grips.

Opening-symbol strokes carry the host wall id in their XDATA, so the axis
grip handler used to answer for them with the wall start/mid/end grips.
"""
import ezdxf

from arquitectura.axis_grips import AxisWallGripHandler, START, CENTER, END
from arquitectura.axis_scene import WallScene
from arquitectura.axis_scene_dxf import (
    is_axis_projection, projection_opening_id, write_scene,
)


class _Legacy:
    def grips(self, entity):
        return None

    def move(self, entity, index, role, point):
        return False

    def drop(self, ctx, entity, index, role, point):
        return None


def _doc_with_window():
    scene = WallScene()
    scene.add_chain([(0, 0), (6, 0)], 0.30)
    wall_id = scene.walls[0].wall_id
    scene.add_opening(wall_id, 0.7, 1.5, "window")
    doc = ezdxf.new("R2010")
    doc.units = 6  # metres
    write_scene(doc, scene)
    return doc, wall_id


def test_carpentry_strokes_have_no_wall_grips():
    doc, _ = _doc_with_window()
    handler = AxisWallGripHandler(_Legacy())
    strokes = [e for e in doc.modelspace()
               if is_axis_projection(e) and projection_opening_id(e)]
    assert strokes, "the window symbol strokes should exist"
    for stroke in strokes:
        assert handler.grips(stroke) == []
        assert handler.preview(stroke, CENTER, (3, 0)) is None
        assert handler.drop(None, stroke, 0, CENTER, (3, 0)) is None


def test_wall_contour_keeps_its_three_grips():
    doc, _ = _doc_with_window()
    handler = AxisWallGripHandler(_Legacy())
    contours = [e for e in doc.modelspace()
                if is_axis_projection(e) and not projection_opening_id(e)]
    assert contours
    for contour in contours:
        grips = handler.grips(contour)
        assert [role for _, _, role in grips] == [START, CENTER, END]
        assert grips[0][:2] == (0.0, 0.0)
        assert grips[1][:2] == (3.0, 0.0)
        assert grips[2][:2] == (6.0, 0.0)
