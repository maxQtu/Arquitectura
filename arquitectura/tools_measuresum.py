# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only accumulated lengths from independent pairs of plan points."""
from __future__ import annotations
from .textos import _t

import math

from core.i18n import tr
from core.units import Units
from tools.base import Tool

from .geometry import point2
from .measurement_dialog import show_measure_sum_dialog
from .tools import _document, _report


_RANGE_ERROR = "The measurement or accumulated total exceeds the supported numeric range."
_FIRST_PROMPT = "Specify the first point [Undo/Reset] (Enter to finish; {count} measures, total {total}):"
_SECOND_PROMPT = "Specify the second point [Undo/Reset] (Enter to finish; {count} measures, total {total}):"


def _point(value):
    try:
        if (isinstance(value, (str, bytes)) or len(value) not in (2, 3)
                or isinstance(value[0], bool) or isinstance(value[1], bool)):
            raise ValueError("A point needs two finite coordinates.")
        point = point2(value)
        if len(value) == 3:
            try:
                z = float(value[2])
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError("Measurement points must lie in the XY plane (Z = 0).") from exc
            if isinstance(value[2], bool) or not math.isfinite(z) or abs(z) > 1e-9:
                raise ValueError("Measurement points must lie in the XY plane (Z = 0).")
        return point
    except (TypeError, IndexError, KeyError, OverflowError) as exc:
        raise ValueError("A point needs two finite coordinates.") from exc


def _sum(values):
    try:
        value = math.fsum(values)
    except (ArithmeticError, ValueError) as exc:
        raise ValueError(_RANGE_ERROR) from exc
    if not math.isfinite(value):
        raise ValueError(_RANGE_ERROR)
    return value


class MeasureSumTool(Tool):
    """Two clicks per measure, with a local list independent of drawing history."""

    modifies_selection = False

    def start(self):
        self.name = "ARCHMEASURESUM"
        self._stage = "first"
        self._first = None
        self._measurements = []
        self._total = 0.0
        self._dialog = None
        self.last_point = None
        try:
            self._doc = _document(self.ctx)
            self._drawing = self._doc.doc
            self._space = self._doc.current_space().block_record_handle
            self._context = self._space_context()
        except ValueError as exc:
            _report(self.ctx, exc)
            self._stage = "done"
            self.ctx.finish()
            return
        try:
            self._dialog = show_measure_sum_dialog(self.ctx, self._finish)
        except RuntimeError:
            # An unavailable GUI must not prevent the command-line sum.
            self.ctx.echo(_t("Medidas acumuladas: ventana no disponible; continúa midiendo en la línea de comandos."))
        self._ask_point()

    def _space_context(self):
        return (getattr(self._doc, "edit_block", None),
                getattr(self._doc, "active_layout", None))

    def _check_target(self):
        if (_document(self.ctx) is not self._doc or self._doc.doc is not self._drawing
                or self._space_context() != self._context
                or self._doc.current_space().block_record_handle != self._space):
            raise ValueError("Continue measuring in the original drawing and space.")

    def _length(self, value):
        # Read the pinned drawing, including after a tab switch followed by
        # Escape. Formatting never converts or rounds the stored lengths.
        return Units.from_doc(self._drawing).length(value)

    def _sync_dialog(self):
        if self._dialog is not None:
            try:
                units = Units.from_doc(self._drawing)
                suffix = f" {units.abbrev}" if units.abbrev and not units.imperial else ""
                self._dialog.update_results(
                    [units.length(value) + suffix for value in self._measurements],
                    units.length(self._total) + suffix,
                    pending=self._stage == "second")
            except RuntimeError:
                # The owner or Qt may already have destroyed the palette.
                self._dialog = None

    def _ask_point(self):
        self._sync_dialog()
        self.prompt(_FIRST_PROMPT if self._stage == "first" else _SECOND_PROMPT,
                    count=len(self._measurements), total=self._length(self._total))

    def _clear_pending(self):
        self._first = None
        self.last_point = None
        self._stage = "first"

    def _finish(self, *, close_dialog=False):
        if self._stage == "done":
            return
        self._clear_pending()
        self._stage = "done"
        self._sync_dialog()
        dialog, self._dialog = self._dialog, None
        if dialog is not None:
            try:
                if close_dialog:
                    dialog.dismiss()
                else:
                    dialog.finish_results()
            except RuntimeError:
                pass
        self.ctx.echo(tr("Accumulated measurements finished: {count} measures; total: {total}.",
                         count=len(self._measurements), total=self._length(self._total)))
        self.ctx.finish()

    def ortho_applies(self):
        return self._stage == "second"

    def on_point(self, point):
        if self._stage not in ("first", "second"):
            return
        try:
            self._check_target()
            point = _point(point)
            if self._stage == "first":
                self._first = self.last_point = point
                self._stage = "second"
                self._ask_point()
                return
            distance = math.hypot(point[0] - self._first[0], point[1] - self._first[1])
            if not math.isfinite(distance):
                raise ValueError(_RANGE_ERROR)
            total = _sum((*self._measurements, distance))
        except ValueError as exc:
            _report(self.ctx, exc)
            return
        self._measurements.append(distance)
        self._total = total
        self._clear_pending()
        self.ctx.echo(tr("Measure {count}: {distance}; accumulated total: {total}.",
                         count=len(self._measurements), distance=self._length(distance),
                         total=self._length(self._total)))
        self._ask_point()

    def on_option(self, text):
        if self._stage not in ("first", "second"):
            return False
        token = self.option(text)
        if token not in ("U", "R"):
            return False
        try:
            self._check_target()
            if token == "R":
                self._measurements.clear()
                self._total = 0.0
                self._clear_pending()
                self.ctx.echo(tr("Accumulated measurements reset; total: {total}.",
                                 total=self._length(self._total)))
            elif self._first is not None:
                self._clear_pending()
                self.ctx.echo(tr("Pending first point discarded."))
            elif self._measurements:
                distance = self._measurements.pop()
                self._total = _sum(self._measurements)
                self.ctx.echo(tr("Last measure removed: {distance}; accumulated total: {total}.",
                                 distance=self._length(distance), total=self._length(self._total)))
            else:
                raise ValueError("There is no completed measure to undo.")
        except ValueError as exc:
            _report(self.ctx, exc)
        self._ask_point()
        return True

    def on_enter(self):
        self._finish()

    def on_cancel(self):
        self._finish(close_dialog=True)

    def preview_segments(self, cursor):
        if self._stage != "second":
            return []
        try:
            self._check_target()
            point = _point(cursor)
            if not math.isfinite(math.dist(self._first, point)):
                return []
            return [(self._first, point)]
        except ValueError:
            return []
