# SPDX-License-Identifier: GPL-3.0-or-later
"""DXF persistence tests: scene XRECORD + generated projection lines."""
import ezdxf
import pytest

from arquitectura.axis_scene import WallScene
from arquitectura.axis_scene_dxf import is_axis_projection, read_scene, write_scene


def room_scene() -> WallScene:
    scene = WallScene()
    scene.add_chain([(0, 0), (5, 0), (5, 4), (0, 4)], 0.24, closed=True)
    scene.add_opening("w_1", 0.5, 0.9, "door")
    return scene


def new_doc():
    doc = ezdxf.new("R2010")
    doc.units = 6  # metres
    return doc


def projection_lines(doc):
    return [e for e in doc.modelspace() if is_axis_projection(e)]


def test_write_then_read_round_trip():
    scene = room_scene()
    doc = new_doc()
    written = write_scene(doc, scene)
    assert written > 0
    assert len(projection_lines(doc)) == written
    restored = read_scene(doc)
    assert restored.to_json() == scene.to_json()


def test_rewrite_is_idempotent():
    scene = room_scene()
    doc = new_doc()
    write_scene(doc, scene)
    first = len(projection_lines(doc))
    write_scene(doc, read_scene(doc))
    assert len(projection_lines(doc)) == first


def test_user_lines_survive_rewrite():
    scene = room_scene()
    doc = new_doc()
    write_scene(doc, scene)
    user_line = doc.modelspace().add_line((10, 10), (11, 11))
    write_scene(doc, read_scene(doc))
    assert user_line in list(doc.modelspace())


def test_empty_document_reads_as_empty_scene():
    scene = read_scene(new_doc())
    assert scene.walls == ()
    assert scene.openings == {}


def test_write_rejects_non_scene():
    with pytest.raises(TypeError):
        write_scene(new_doc(), object())


def test_unknown_projection_marker_is_preserved():
    scene = room_scene()
    doc = new_doc()
    write_scene(doc, scene)
    doc.appids.new("INGECAD_ARCH_AXIS_VIEW") if (
        "INGECAD_ARCH_AXIS_VIEW" not in doc.appids) else None
    future = doc.modelspace().add_line((20, 20), (21, 21))
    future.set_xdata("INGECAD_ARCH_AXIS_VIEW",
                     [(1000, "axis-view-v99"), (1000, "w_1")])
    write_scene(doc, read_scene(doc))
    assert future in list(doc.modelspace())


def test_failed_write_rolls_back_everything(monkeypatch):
    scene = room_scene()
    doc = new_doc()
    write_scene(doc, scene)
    before_handles = {e.dxf.handle for e in projection_lines(doc)}
    before_payload = read_scene(doc).to_json()

    moved = room_scene()
    moved.move("w_1", 0, -1)

    import arquitectura.roof_plan as roof_plan

    def explode(doc_, scene_):
        raise RuntimeError("roof sync failed")

    monkeypatch.setattr(roof_plan, "sync_roof_plan", explode)
    with pytest.raises(RuntimeError):
        write_scene(doc, moved)
    assert {e.dxf.handle for e in projection_lines(doc)} == before_handles
    assert read_scene(doc).to_json() == before_payload


def test_failed_first_write_leaves_no_trace(monkeypatch):
    doc = new_doc()
    import arquitectura.roof_plan as roof_plan

    def explode(doc_, scene_):
        raise RuntimeError("roof sync failed")

    monkeypatch.setattr(roof_plan, "sync_roof_plan", explode)
    with pytest.raises(RuntimeError):
        write_scene(doc, room_scene())
    assert projection_lines(doc) == []
    assert read_scene(doc).walls == ()
    assert "ARQ-MUROS" not in doc.layers
    assert "INGECAD_ARCH_AXIS_VIEW" not in doc.appids
