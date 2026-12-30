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
        lambda document, wall: dict(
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
