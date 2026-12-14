# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only included-area query tool with temporary boundary highlight."""
from __future__ import annotations

import math

from core.i18n import tr
from ezdxf.math import bulge_to_arc
from tools.base import Tool

from .annotations import metres_per_unit
from .roomdetect import room_boundary_at
from .roomgeometry import room_boundary_geometry
from .tools import _document, _report
from .measurement_dialog import show_measurement_result


class IncludedAreaTool(Tool):
    """Report and temporarily highlight the closed region containing a point.

    The tool is deliberately read-only: the highlight is an overlay supplied
    by the Tool API and no DXF entities or history commands are created.
    """

    command = "ARCHAREAINCLUDED"
    wants_selection = False
    modifies_selection = False

    def start(self):
        self.name = self.command
        self._highlight = []
        try:
            self._doc = _document(self.ctx)
            self._factor = metres_per_unit(self._doc)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self.prompt("Pick a point inside the area to measure:")

    def ortho_applies(self):
        return False

    @staticmethod
    def _boundary_segments(points, bulges):
        """Return display segments for straight and bulged boundary edges."""
        result = []
        count = len(points)
        for index, start in enumerate(points):
            end = points[(index + 1) % count]
            bulge = float(bulges[index]) if index < len(bulges) else 0.0
            a = (float(start[0]), float(start[1]))
            b = (float(end[0]), float(end[1]))
            if abs(bulge) <= 1e-12:
                result.append((a, b))
                continue

            center, start_angle, end_angle, radius = bulge_to_arc(a, b, bulge)
            sweep = end_angle - start_angle
            if sweep <= 0:
                sweep += math.tau
            # bulge_to_arc always returns the CCW representation; for negative
            # bulges it swaps the arc endpoints, so reverse the sampled points
            # to preserve the original boundary direction.
            steps = max(8, min(96, int(math.ceil(sweep / math.radians(7.5)))))
            samples = [
                (center.x + radius * math.cos(start_angle + sweep * i / steps),
                 center.y + radius * math.sin(start_angle + sweep * i / steps))
                for i in range(steps + 1)
            ]
            if bulge < 0:
                samples.reverse()
            result.extend(zip(samples, samples[1:]))
        return list(result)

    def on_point(self, point):
        try:
            boundary = room_boundary_at(self._doc, point, tolerant_openings=True)
            geometry = room_boundary_geometry(boundary.points, boundary.bulges)
            area = geometry.area * self._factor * self._factor
            if not math.isfinite(area):
                raise ValueError("Area measurement exceeds the supported numeric range.")
            highlight = self._boundary_segments(boundary.points, boundary.bulges)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.prompt("Pick a point inside the area to measure:")
            return

        self._highlight = highlight
        formatted_area = f"{area:.2f}"
        self.ctx.echo(tr("Included area: {area} m²", area=formatted_area))
        show_measurement_result(self.ctx, f"Superficie incluida = {formatted_area} m²")
        self.prompt("Pick another area, or press Enter/Esc to finish:")

    def overlay(self, cursor):
        # "chosen" is the official Tool API highlight role: it uses the
        # selection/highlight colour without creating drawing entities.
        return {"chosen": self._highlight} if self._highlight else {}

    def on_enter(self):
        self.ctx.finish()
