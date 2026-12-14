# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in selection-based intelligent wall editing.

These tools deliberately do NOT register as MOVE or ERASE.  IngeCAD's
original commands remain untouched; projected axis-wall faces are edited
through dedicated Arquitectura commands using native selection dialogs.
"""
from .tools_axis_native import AxisAwareMoveTool, AxisAwareEraseTool


class AxisSelectionMoveTool(AxisAwareMoveTool):
    """Select wall faces (or CAD lines), then move as one undoable operation."""

    def start(self):
        super().start()
        self.name = 'ARCHAXISSELMOVE'


class AxisSelectionDeleteTool(AxisAwareEraseTool):
    """Select wall faces (or CAD lines), then delete as one undoable operation."""

    def start(self):
        super().start()
        self.name = 'ARCHAXISSELDELETE'
