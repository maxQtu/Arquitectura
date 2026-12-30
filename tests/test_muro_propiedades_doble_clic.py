# SPDX-License-Identifier: GPL-3.0-or-later
"""Ctrl+double click on a smart wall opens its properties; plain double
click keeps repeating the wall. The hook receives PluginContext (host,
document, start_tool, echo, execute) with no ``services``."""
from types import SimpleNamespace

import ezdxf

from arquitectura import plugin_hooks
from arquitectura.axis_scene import WallScene
from arquitectura.axis_scene_dxf import (
    is_axis_projection, projection_opening_id, read_scene, write_scene,
)
from arquitectura import tools_axis_properties
import core.xrefs


def _doc_with_wall():
    from core.commands import Command
    if not hasattr(Command, "space"):
        def space(self, doc):
            self._space = doc.doc.modelspace()
            return self._space
        Command.space = space
    doc = ezdxf.new("R2018")
    doc.units = 6  # metres
    scene = WallScene()
    scene.add_chain([(0, 0), (5, 0), (5, 4)], 0.24)
    scene.add_opening("w_1", 0.5, 0.9, "door")
    write_scene(doc, scene)
    face = next(e for e in doc.modelspace()
                if is_axis_projection(e) and not projection_opening_id(e))
    return doc, face


def _fake_qt(monkeypatch):
    """PySide6 mínimo: el entorno de tests no tiene libEGL para QtGui."""
    import sys
    import types

    class _Meta(type):
        def __getattr__(cls, _name):
            return 1

    class _Widget(metaclass=_Meta):
        def __init__(self, *_a, **_k):
            pass

        def __getattr__(self, _name):
            return lambda *_a, **_k: None

    class _Module(types.ModuleType):
        def __getattr__(self, _name):
            return _Widget

    pyside = _Module("PySide6")
    for name in ("QtCore", "QtGui", "QtWidgets"):
        module = _Module(f"PySide6.{name}")
        setattr(pyside, name, module)
        monkeypatch.setitem(sys.modules, f"PySide6.{name}", module)
    monkeypatch.setitem(sys.modules, "PySide6", pyside)
    i18n = types.ModuleType("core.i18n")
    i18n.tr = lambda text, **kwargs: text.format(**kwargs) if kwargs else text
    monkeypatch.setitem(sys.modules, "core.i18n", i18n)


def _ctx(doc):
    started, executed, echoed = [], [], []
    document = SimpleNamespace(doc=doc, dirty=False)
    ctx = SimpleNamespace(
        document=document, host=SimpleNamespace(),
        start_tool=started.append, echo=echoed.append,
        execute=lambda command: (executed.append(command),
                                 command.do(document)),
    )
    assert not hasattr(ctx, "services")
    return ctx, started, executed, echoed


def test_ctrl_double_click_wall_edits_thickness_undoably(monkeypatch):
    doc, face = _doc_with_wall()
    ctx, started, executed, echoed = _ctx(doc)
    _fake_qt(monkeypatch)
    monkeypatch.setattr(core.xrefs, "is_xref_insert", lambda e: False, raising=False)
    monkeypatch.setattr(plugin_hooks, "_ctrl_pressed", lambda: True)
    monkeypatch.setattr(
        tools_axis_properties, "edit_dialog",
        lambda document, wall, host=None: dict(
            thickness=0.30, layer=wall.layer, color=wall.color,
            linetype=wall.linetype, lineweight=wall.lineweight,
            height_m=wall.height_m, next_slab=None))
    assert plugin_hooks.on_double_click(ctx, face) is True
    assert started == []  # no repeat-wall tool
    assert len(executed) == 1, echoed
    scene = read_scene(doc)
    assert scene.get("w_1").thickness == 0.30
    assert scene.openings  # hosted carpentry survives the regeneration
    executed[0].undo(ctx.document)
    assert read_scene(doc).get("w_1").thickness == 0.24


def test_plain_double_click_wall_still_repeats(monkeypatch):
    doc, face = _doc_with_wall()
    ctx, started, executed, echoed = _ctx(doc)
    _fake_qt(monkeypatch)
    monkeypatch.setattr(core.xrefs, "is_xref_insert", lambda e: False, raising=False)
    monkeypatch.setattr(plugin_hooks, "_ctrl_pressed", lambda: False)
    assert plugin_hooks.on_double_click(ctx, face) is True
    assert started == ["ARCHCHAIN"]
    assert executed == []
    assert ctx.host._arquitectura_repeat_wall["thickness"] == 0.24


def test_wall_layers_round_trip_and_inner_lines():
    from arquitectura.axis_walls import WallLayer
    doc, face = _doc_with_wall()
    scene = read_scene(doc)
    layers = (WallLayer("Hoja exterior", 0.115, "Ladrillo cara vista", 40),
              WallLayer("Cámara", 0.05, "Aire", 9),
              WallLayer("Hoja interior", 0.075, "Tabicón", 153))
    scene.edit_wall_properties(
        ("w_1",), thickness=0.24, layer="ARQ-MUROS", color=256,
        linetype="BYLAYER", lineweight=-1, layers=layers)
    write_scene(doc, scene)
    restored = read_scene(doc)
    assert restored.get("w_1").layers == layers
    # Two inner boundaries, clipped by the door opening on w_1.
    inner = [e for e in doc.modelspace()
             if e.has_xdata("INGECAD_ARCH_AXIS_VIEW")
             and "wall-layer" in [t.value for t in e.get_xdata("INGECAD_ARCH_AXIS_VIEW")]]
    assert len(inner) == 4  # 2 boundaries x 2 spans around the door
    assert {e.dxf.color for e in inner} == {9, 153}
    # Old drawings without layers still open, and rewriting keeps them.
    write_scene(doc, restored)
    assert read_scene(doc).get("w_1").layers == layers


def test_wall_layers_must_add_up_to_thickness():
    import pytest
    from arquitectura.axis_walls import AxisWall, WallLayer
    from arquitectura.tools_axis_properties import parse_layers
    with pytest.raises(ValueError, match="no cuadran"):
        AxisWall("w_x", (0, 0), (5, 0), 0.24,
                 layers=(WallLayer("Hoja", 0.10),))
    with pytest.raises(ValueError, match="no cuadran"):
        parse_layers([("Hoja", "0.10", "", "256")], 0.24)
    layers = parse_layers(
        [("Exterior", "0,115", "Ladrillo", "40"),
         ("Interior", "0.125", "Tabicón", "153"), ("", "", "", "")], 0.24)
    assert [layer.thickness for layer in layers] == [0.115, 0.125]
    assert parse_layers([], 0.24) == ()


def _edit(scene, wall_id, thickness, align, layers=None):
    wall = scene.get(wall_id)
    scene.edit_wall_properties(
        (wall_id,), thickness=thickness, layer=wall.layer,
        color=wall.color, linetype=wall.linetype,
        lineweight=wall.lineweight, layers=layers, align=align)
    return scene.get(wall_id)


def test_fixed_face_left_right_center_straight_wall():
    import math
    from arquitectura.axis_scene import WallScene
    # Wall east along +x: left face is north (y=+t/2), right south.
    for align, left_y, right_y in (("left", 0.12, -0.18),
                                   ("center", 0.15, -0.15),
                                   ("right", 0.18, -0.12)):
        scene = WallScene()
        scene.add_chain([(0, 0), (5, 0)], 0.24)
        wall = _edit(scene, "w_1", 0.30, align)
        q = wall.quad()  # right face q0-q1, left face q3-q2
        assert math.isclose(q[0][1], right_y, abs_tol=1e-9), align
        assert math.isclose(q[3][1], left_y, abs_tol=1e-9), align
        # Shrinking keeps the same face fixed too.
        wall = _edit(scene, "w_1", 0.24, align)
        q = wall.quad()
        assert math.isclose(q[0][1], -0.12 if align != "left" else -0.12,
                            abs_tol=1e-9)
        assert math.isclose(q[3][1], 0.12, abs_tol=1e-9)


def test_fixed_face_with_layers_sum_and_opening():
    from arquitectura.axis_scene import WallScene
    from arquitectura.axis_walls import WallLayer
    scene = WallScene()
    scene.add_chain([(0, 0), (5, 0)], 0.24)
    scene.add_opening("w_1", 0.5, 0.9, "door")
    layers = (WallLayer("Exterior", 0.20, "Ladrillo", 40),
              WallLayer("Interior", 0.10, "Tabicón", 153))
    wall = _edit(scene, "w_1", 0.30, "left", layers=layers)
    assert wall.layers == layers
    assert wall.quad()[3][1] == 0.12  # left face did not move
    assert scene.openings  # hosted door survives


def test_fixed_face_curved_wall():
    import math
    from arquitectura.axis_scene import WallScene
    for align, inner, outer in (("left", 1.88, 2.18),
                                ("center", 1.85, 2.15),
                                ("right", 1.82, 2.12)):
        scene = WallScene()
        scene.add_arc((0, 0), 2.0, 0, 90, 0.24)
        wall_id = next(iter(scene._walls))
        wall = _edit(scene, wall_id, 0.30, align)
        assert math.isclose(wall.radius - wall.thickness / 2, inner,
                            abs_tol=1e-9), align
        assert math.isclose(wall.radius + wall.thickness / 2, outer,
                            abs_tol=1e-9), align


def test_wall_guide_geometry_marks_left_right_and_fixed_face():
    from arquitectura.axis_scene import WallScene
    from arquitectura.wall_guide import guide_geometry
    scene = WallScene()
    scene.add_chain([(0, 0), (5, 0)], 0.24)
    wall = scene.get("w_1")
    fixed, other, arrow, labels = guide_geometry(wall, "left")
    assert fixed[0][1] == 0.12  # dashed line on the left (north) face
    assert dict((text, point) for point, text in labels)["I"][1] > 0.12
    assert dict((text, point) for point, text in labels)["D"][1] < -0.12
    fixed, *_ = guide_geometry(wall, "right")
    assert fixed[0][1] == -0.12
    fixed, *_ = guide_geometry(wall, "center")
    assert fixed == [(0.0, 0.0), (5.0, 0.0)]  # axis
    # Curved: left is inner, right is outer.
    scene = WallScene()
    scene.add_arc((0, 0), 2.0, 0, 90, 0.24)
    wall = next(iter(scene._walls.values()))
    fixed, other, arrow, labels = guide_geometry(wall, "left")
    import math
    assert math.isclose(math.hypot(*fixed[0]), 1.88, abs_tol=1e-9)
    points = dict((text, point) for point, text in labels)
    assert math.hypot(*points["I"]) < 1.88 < math.hypot(*points["D"])


def test_ctrl_double_click_fixed_face_undoable(monkeypatch):
    doc, face = _doc_with_wall()
    ctx, started, executed, echoed = _ctx(doc)
    _fake_qt(monkeypatch)
    monkeypatch.setattr(core.xrefs, "is_xref_insert", lambda e: False,
                        raising=False)
    monkeypatch.setattr(plugin_hooks, "_ctrl_pressed", lambda: True)
    monkeypatch.setattr(
        tools_axis_properties, "edit_dialog",
        lambda document, wall, host=None: dict(
            thickness=0.30, layer=wall.layer, color=wall.color,
            linetype=wall.linetype, lineweight=wall.lineweight,
            height_m=wall.height_m, next_slab=None, align="left"))
    assert plugin_hooks.on_double_click(ctx, face) is True
    wall = read_scene(doc).get("w_1")
    assert wall.thickness == 0.30
    assert wall.quad()[3][1] == 0.12  # left face fixed
    executed[0].undo(ctx.document)
    wall = read_scene(doc).get("w_1")
    assert wall.thickness == 0.24 and wall.start == (0.0, 0.0)
