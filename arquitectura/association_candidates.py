# SPDX-License-Identifier: GPL-3.0-or-later
"""One read-only model-space inventory for a run of association plans.

Never persist this across commands, undo, redo, document switches or writes.
Each planner still validates ownership, types, locks and its own metadata.
An applied plan invalidates the inventory before the next stage.
"""
from __future__ import annotations

_APPIDS = ("INGECAD_ARCH", "INGECAD_ARQ_QUANTITIES", "INGECAD_ARQ_TEXT",
           "INGECAD_ARQ_DIMENSIONS", "INGECAD_ARQ_PARCEL_TABLE")


class AssociationCandidates:
    def __init__(self, drawing):
        self.drawing = drawing
        self.invalidate()

    def invalidate(self):
        self._tagged = None
        self._inserts = None

    def _build(self):
        if self._tagged is not None:
            return
        tagged = {appid: [] for appid in _APPIDS}
        inserts = []
        for entity in self.drawing.modelspace():
            if not entity.is_alive:
                continue
            if entity.dxftype() == "INSERT":
                inserts.append(entity)
            xdata = entity.xdata
            if xdata is not None:
                for appid in _APPIDS:
                    if appid in xdata:
                        tagged[appid].append(entity)
        self._tagged = tagged
        self._inserts = inserts

    def tagged(self, appid):
        self._build()
        return self._tagged[appid]

    def inserts(self):
        self._build()
        return self._inserts
