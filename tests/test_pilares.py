import json
from types import SimpleNamespace

import ezdxf
import pytest
from ezdxf.entities import Circle, LWPolyline

from arquitectura.pillarassoc import bind_details, make_details
from arquitectura.pillars import ResizePillarCommand, measure_pillar, rectangular_points


def _document_with(entity, shape):
    doc = ezdxf.new("R2018")
    doc.appids.add("INGECAD_ARCH")
    doc.layers.add("ARQ-PILARES")
    entity.set_xdata("INGECAD_ARCH", [(1000, json.dumps(
        {"schema": 2, "type": "pillar", "shape": shape}))])
    doc.modelspace().add_entity(entity)
    details = make_details(entity)
    for detail in details:
        doc.modelspace().add_entity(detail)
    bind_details(entity, details)
    return SimpleNamespace(doc=doc, dirty=False), details


def test_pillar_cross_is_color_9_and_measure_rectangular():
    entity = LWPolyline.new(dxfattribs={"layer": "ARQ-PILARES", "color": 250})
    entity.set_points(rectangular_points((5, 5), .3, .4, 30, "center"), format="xy")
    entity.closed = True
    _, details = _document_with(entity, "rectangular")
    assert [d.dxf.color for d in details[1:]] == [9, 9]
    measured = measure_pillar(entity)
    assert abs(measured["width"] - .3) < 1e-9
    assert abs(measured["depth"] - .4) < 1e-9
    assert abs(measured["angle"] - 30) < 1e-6
    assert measured["center"] == (5.0, 5.0)


def test_measure_and_resize_circular(monkeypatch):
    import core.actions

    def restore(entity, snapshot):
        for key, value in snapshot.dxf.all_existing_dxf_attribs().items():
            entity.dxf.set(key, value)

    monkeypatch.setattr(core.actions, "_restore_entity", restore, raising=False)
    entity = Circle.new(dxfattribs={"layer": "ARQ-PILARES", "color": 250,
                                    "center": (2, 3), "radius": .15})
    document, details = _document_with(entity, "circular")
    assert measure_pillar(entity)["diameter"] == .3
    command = ResizePillarCommand(document, entity, (.5,))
    command.do(document)
    assert measure_pillar(entity)["diameter"] == .5
    assert [d.dxf.color for d in details[1:]] == [9, 9]
    command.undo(document)
    assert measure_pillar(entity)["diameter"] == .3


def test_double_click_hook_copies_pillar_first():
    from arquitectura.plugin_hooks import on_double_click
    entity = LWPolyline.new(dxfattribs={"layer": "ARQ-PILARES", "color": 250})
    entity.set_points(rectangular_points((5, 5), .3, .4, 0, "center"), format="xy")
    entity.closed = True
    document, details = _document_with(entity, "rectangular")
    started = []
    # Real PluginContext from the host hook: .host/.document/.start_tool/.echo,
    # and NO .services (that only exists on the native ToolContext).
    ctx = SimpleNamespace(document=document, host=SimpleNamespace(),
                          start_tool=started.append, echo=lambda m: None)
    assert not hasattr(ctx, "services")
    assert on_double_click(ctx, details[0]) is True  # click on the fill
    assert started == ["ARCHPILLARRECT"]
    started.clear()
    assert on_double_click(ctx, details[1]) is True  # click on the cross
    assert started == ["ARCHPILLARRECT"]
    # Dimensions and angle are handed to the placement tool via the host.
    command, doc, dimensions = ctx.host._arquitectura_structure_dimensions
    assert (command, doc) == ("ARCHPILLARRECT", document)
    assert dimensions == pytest.approx((.3, .4))
    assert ctx.host._arquitectura_pillar_repeat == {"angle": 0.0, "anchor": "center"}
