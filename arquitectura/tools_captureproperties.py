# SPDX-License-Identifier: GPL-3.0-or-later
"""Capture an entity's drawing properties as the current properties."""
from __future__ import annotations
from .textos import _t

from core import layers
from core.i18n import tr
from tools.base import Tool

from .tools import _document, _report


def capture_entity_properties(document, entity) -> dict[str, object]:
    """Make *entity*'s layer and common graphic properties current.

    Values are copied exactly as stored on the selected entity.  In
    particular ByLayer/ByBlock sentinels remain ByLayer/ByBlock instead of
    being resolved to the layer's visible colour or linetype.
    """
    if entity is None or not getattr(entity, "is_alive", True):
        raise ValueError("Select a valid object.")

    dxf = getattr(entity, "dxf", None)
    if dxf is None:
        raise ValueError("The selected object has no drawing properties.")

    layer_name = str(dxf.get("layer", "0"))
    if layer_name not in document.doc.layers:
        raise ValueError(_t('Layer "{a0}" is not available in the current drawing.', a0=layer_name))

    color = int(dxf.get("color", 256))
    linetype = str(dxf.get("linetype", "ByLayer"))
    lineweight = int(dxf.get("lineweight", -1))
    try:
        ltscale = float(dxf.get("ltscale", 1.0))
    except (TypeError, ValueError):
        ltscale = 1.0
    if ltscale <= 0:
        ltscale = 1.0

    layers.set_current_layer(document, layer_name)
    layers.set_current_property(document, "color", color)
    layers.set_current_property(document, "linetype", linetype)
    layers.set_current_property(document, "lineweight", lineweight)
    document.doc.header["$CELTSCALE"] = ltscale
    document.dirty = True

    return {
        "layer": layer_name,
        "color": color,
        "linetype": linetype,
        "lineweight": lineweight,
        "ltscale": ltscale,
    }


class CapturePropertiesTool(Tool):
    """Pick one entity and make its properties current for subsequent work."""

    entity_picker = True
    wants_selection = False

    def start(self):
        self.name = "ARCHCAPTUREPROPERTIES"
        try:
            self._doc = _document(self.ctx)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self.prompt(tr("Select object to capture properties:"))

    def ortho_applies(self):
        return False

    def on_point(self, point):
        picker = getattr(self.ctx.services, "pick_entity", None)
        entity = picker(point) if picker else None
        if entity is None:
            _report(self.ctx, ValueError("Select a valid object."))
            return
        try:
            values = capture_entity_properties(self._doc, entity)
        except ValueError as exc:
            _report(self.ctx, exc)
            return
        self.ctx.echo(tr(
            "Current properties captured: layer {layer}, color {color}, linetype {linetype}, lineweight {lineweight}.",
            layer=values["layer"], color=values["color"], linetype=values["linetype"],
            lineweight=values["lineweight"],
        ))
        self.ctx.finish()

    def on_enter(self):
        self.ctx.finish()

    def on_cancel(self):
        self.ctx.finish()
