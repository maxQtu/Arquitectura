# SPDX-License-Identifier: GPL-3.0-or-later
"""Updating a view DXF must not keep remnants of earlier generations.

Alfonso's BARANDILLAS __VISTAS.dxf carried 13 unmarked anchor ticks on
ARQ_VISTAS$0$ARQ_VISTAS$4$ARQ-BARANDILLAS (floating in the east
elevation) that every update preserved as "manual", plus one prefixed
copy of every generated layer per update.
"""
import sys
import types

import ezdxf

from arquitectura.automatic_views_2d import RECORD, VIEW_APPID
from arquitectura.view_update_2d import merge_manual


def _doc():
    doc = ezdxf.new("R2018")
    doc.appids.new(VIEW_APPID)
    doc.rootdict.add_xrecord(RECORD).reset([(1, "{}")])
    return doc


def test_update_drops_stale_remnants_and_prefixed_layers(monkeypatch):
    fake = types.ModuleType("core.document")
    fake.Document = lambda doc, path=None: doc
    monkeypatch.setitem(sys.modules, "core.document", fake)

    old = _doc()
    for n in range(6):
        old.layers.new(f"ARQ_VISTAS${n}$ARQ-BARANDILLAS")
    space = old.modelspace()
    generated = space.add_line((0, 0), (1, 0),
                               dxfattribs={"layer": "ARQ_VISTAS$5$ARQ-BARANDILLAS"})
    generated.set_xdata(VIEW_APPID, [(1000, "Alzado Este")])
    # Remnant of an older generation: no ownership tag, prefixed layer.
    old.layers.new("ARQ_VISTAS$0$ARQ_VISTAS$4$ARQ-BARANDILLAS")
    space.add_line((8, -1.7), (8.1, -1.7),
                   dxfattribs={"layer": "ARQ_VISTAS$0$ARQ_VISTAS$4$ARQ-BARANDILLAS"})
    old.layers.new("MANUAL")
    space.add_line((0, 5), (1, 5), dxfattribs={"layer": "MANUAL"})

    new = _doc()
    new.layers.new("ARQ-BARANDILLAS")
    fresh = new.modelspace().add_line(
        (0, 0), (2, 0), dxfattribs={"layer": "ARQ-BARANDILLAS"})
    fresh.set_xdata(VIEW_APPID, [(1000, "Alzado Este")])

    class _New:
        doc = new
        path = "vistas.dxf"

    merged, manual_count, _groups, warnings = merge_manual(
        old, _New(), {"version": 2, "counts": [["Alzado Este", 1]]},
        (("Alzado Este", 1),))

    layers = [e.dxf.layer for e in merged.modelspace()]
    assert manual_count == 1  # only the MANUAL line
    assert layers.count("MANUAL") == 1
    assert layers.count("ARQ-BARANDILLAS") == 1
    assert not any("$" in name for name in layers)
    assert not any("$" in layer.dxf.name for layer in merged.layers)
    assert not any("manuales" in w and "13" in w for w in warnings)
