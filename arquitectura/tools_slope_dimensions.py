# SPDX-License-Identifier: GPL-3.0-or-later
"""Slope percentage dimensions sharing the native angular selection workflow."""
from __future__ import annotations

from . import dimensions
from .tools_angular_dimensions import ArchitectureAngularDimensionTool


class ArchitectureSlopeDimensionTool(ArchitectureAngularDimensionTool):
    """Select two straight edges or three points and place the percentage arc."""

    command_name = "ARCHSLOPEDIMENSION"
    first_prompt = "Select first line or straight polyline segment, or press Enter to specify the slope vertex:"
    arc_prompt = "Specify slope dimension arc position:"
    created_message = "Architectural slope dimension created: {value}."

    def _build_dimension(self, *args, **kwargs):
        return dimensions.add_arch_slope_dimension(*args, **kwargs)

    def _measurement_text(self, dimension):
        return dimensions.slope_percentage_text(dimension.get_measurement())
