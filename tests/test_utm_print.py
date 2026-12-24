# SPDX-License-Identifier: GPL-3.0-or-later
"""UTM printing precision and paste-at-original-coordinates."""
import math
import pathlib

import pytest

from arquitectura.advanced_print.frame_pdf import Frame, _shifted_frame, shift_scene

OX, OY = 512345.678, 4201234.567


class _Geom:
    def __init__(self, x, y):
        self.x, self.y = x, y
    def translated(self, dx, dy):
        return _Geom(self.x + dx, self.y + dy)


class _PathItem:
    def __init__(self):
        self._path = _Geom(OX + 1, OY + 2)
    def parentItem(self):
        return None
    def childItems(self):
        return []
    def prepareGeometryChange(self):
        pass
    def path(self):
        return self._path
    def setPath(self, path):
        self._path = path


class _Pos:
    def __init__(self, x, y):
        self._x, self._y = x, y
    def x(self):
        return self._x
    def y(self):
        return self._y


class _TextItem:
    def __init__(self):
        self._pos = _Pos(OX + 3, OY + 4)
    def parentItem(self):
        return None
    def childItems(self):
        return []
    def pos(self):
        return self._pos
    def setPos(self, x, y):
        self._pos = _Pos(x, y)


class _Scene:
    def __init__(self, items):
        self._items = items
    def items(self):
        return list(self._items)
    def invalidate(self):
        pass


def test_shift_scene_bakes_origin_into_geometry():
    path_item, text_item = _PathItem(), _TextItem()
    scene = _Scene([path_item, text_item])
    shift_scene(scene, OX, OY)
    assert (path_item.path().x, path_item.path().y) == (1, 2)
    assert (text_item.pos().x(), text_item.pos().y()) == (3, 4)
    # wrappers kept alive on the scene
    assert scene._arquitectura_items == [path_item, text_item]


def test_shifted_frame_axis_aligned_and_rotated():
    frame = Frame('FOR_A3', '1', (420, 297),
                  (OX, OY, OX + 21, OY + 14.85),
                  (OX, OY, OX + 21, OY + 14.85), 0.0)
    shifted = _shifted_frame(frame, OX + 10.5, OY + 7.425)
    assert shifted.bounds == pytest.approx((-10.5, -7.425, 10.5, 7.425))
    assert shifted.rect == pytest.approx(shifted.bounds)
    angle = 0.1
    c, s = math.cos(angle), math.sin(angle)
    rect = tuple(v for p in ((OX, OY), (OX + 21, OY + 14.85))
                 for v in (p[0] * c + p[1] * s, -p[0] * s + p[1] * c))
    rotated = Frame('FOR_A3', '1', (420, 297), rect,
                    (OX, OY, OX + 21, OY + 14.85), angle)
    shifted = _shifted_frame(rotated, OX, OY)
    assert shifted.bounds == pytest.approx((0, 0, 21, 14.85))
    assert shifted.rect[:2] == pytest.approx((0, 0))


def test_pasteorig_registered():
    init = pathlib.Path('arquitectura/__init__.py').read_text()
    assert '"PASTEORIG": paste_original_command' in init
    assert '"ARCHPASTEORIG": paste_original_command' in init
    clipboard = pathlib.Path('arquitectura/axis_clipboard.py').read_text()
    assert 'PasteWalls(document, sources, originals, base, base, payload)' in clipboard
    assert 'PasteCommand(sources, 0., 0., originals=originals)' in clipboard
