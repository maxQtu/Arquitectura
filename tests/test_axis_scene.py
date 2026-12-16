# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure-geometry tests for the axis wall scene (no host, no DXF)."""
import pytest

from arquitectura.axis_scene import WallScene


def room_scene() -> WallScene:
    scene = WallScene()
    scene.add_chain([(0, 0), (5, 0), (5, 4), (0, 4)], 0.24, closed=True)
    return scene


def test_closed_chain_creates_four_walls():
    scene = room_scene()
    assert [wall.wall_id for wall in scene.walls] == ["w_1", "w_2", "w_3", "w_4"]
    assert all(wall.thickness == 0.24 for wall in scene.walls)


def test_json_round_trip_is_exact():
    scene = room_scene()
    scene.add_opening("w_1", 0.5, 0.9, "door")
    payload = scene.to_json()
    restored = WallScene.from_json(payload)
    assert restored.to_json() == payload
    assert len(restored.walls) == 4
    assert len(restored.openings) == 1


def test_undo_redo_opening():
    scene = room_scene()
    scene.add_opening("w_1", 0.5, 0.9, "door")
    assert len(scene.openings) == 1
    assert scene.undo()
    assert len(scene.openings) == 0
    assert scene.redo()
    assert len(scene.openings) == 1


def test_invalid_opening_is_rejected_without_mutating():
    scene = room_scene()
    scene.add_opening("w_1", 0.5, 0.9, "door")
    before = scene.to_json()
    with pytest.raises(ValueError):
        scene.add_opening("w_1", 0.02, 2.0, "window")
    assert scene.to_json() == before


def test_projection_has_geometry():
    scene = room_scene()
    scene.add_opening("w_1", 0.5, 0.9, "door")
    assert len(scene.projection()) > 0


def test_duplicate_wall_id_is_rejected():
    scene = room_scene()
    with pytest.raises(ValueError):
        WallScene([scene.walls[0], scene.walls[0]])
