# SPDX-License-Identifier: GPL-3.0-or-later
"""An inclined native line with inclination in degrees and a temporary reference."""
from __future__ import annotations

from dataclasses import dataclass
import math

from ezdxf.entities import Line

from core import actions as cad_actions
from .actions import _check_modelspace
from . import slope


_RANGE_ERROR = "Angle line geometry exceeds the supported numeric range."
_ANGLE_ERROR = "Enter a finite angle in degrees greater than -90 and less than 90."
_SLOPE_MESSAGES = {
    "Ramp slope geometry exceeds the supported numeric range.": _RANGE_ERROR,
    "Ramp slope points must lie in the XY plane (Z = 0).":
        "Angle line points must lie in the XY plane (Z = 0).",
    "The ramp reference axis needs two finite coordinates.":
        "The angle reference axis needs two finite coordinates.",
    "The ramp reference axis must have a nonzero finite length.":
        "The angle reference axis must have a nonzero finite length.",
    "The ramp drawing layer no longer exists.":
        "The angle drawing layer no longer exists.",
    "The ramp drawing layer is locked.": "The angle drawing layer is locked.",
    "The ramp line is unavailable for this operation.":
        "The angle line is unavailable for this operation.",
}


def _from_slope(operation, *args, **kwargs):
    """Reuse checked native-line primitives without showing ramp-specific text."""
    try:
        return operation(*args, **kwargs)
    except ValueError as exc:
        message = _SLOPE_MESSAGES.get(str(exc))
        if message is not None:
            raise ValueError(message) from exc
        raise


def _point(value):
    return _from_slope(slope._point, value)


def validate_angle(value):
    angle = slope._number(value, _ANGLE_ERROR)
    if not -90.0 < angle < 90.0:
        raise ValueError(_ANGLE_ERROR)
    return angle


def _product(*values):
    """Multiply finite factors without losing a representable final result."""
    mantissa, exponent = 1.0, 0
    for value in values:
        part, power = math.frexp(value)
        mantissa *= part
        exponent += power
    try:
        result = math.ldexp(mantissa, exponent)
    except OverflowError as exc:
        raise ValueError(_RANGE_ERROR) from exc
    if not math.isfinite(result) or (all(value != 0 for value in values) and result == 0):
        raise ValueError(_RANGE_ERROR)
    return result


def _angle_rise(run, angle):
    if angle == 0:
        return 0.0
    absolute = abs(angle)
    if absolute < 1e-7:
        # tan(x) rounds to x at this scale. Combining the three factors
        # avoids losing a subnormal degree value during degrees-to-radians.
        return _product(run, angle, math.pi / 180.0)
    if absolute == 45.0:
        tangent = 1.0
    elif absolute > 45.0:
        # Evaluate the small complementary angle: forming radians near pi/2
        # would amplify its rounding error into a large error in elevation.
        tangent = 1.0 / math.tan(math.radians(90.0 - absolute))
    else:
        tangent = math.tan(math.radians(absolute))
    return _product(run, math.copysign(tangent, angle))


def _endpoint(start, run, rise, axis):
    endpoint = _from_slope(slope._endpoint, start, run, rise, axis)
    delta = tuple(endpoint[i] - start[i] for i in (0, 1))
    represented_run = math.fsum(delta[i] * axis[i] for i in (0, 1))
    represented_rise = math.fsum((delta[0] * -axis[1], delta[1] * axis[0]))
    # Absolute coordinate tolerances alone can accept a large relative
    # change in a tiny elevation at a distant origin. Reject that geometry
    # instead of silently drawing a materially different inclination.
    if (not math.isclose(represented_run, run, rel_tol=1e-9, abs_tol=0.0)
            or (rise != 0 and not math.isclose(represented_rise, rise,
                                             rel_tol=1e-9, abs_tol=0.0))):
        raise ValueError(_RANGE_ERROR)
    return endpoint


@dataclass(frozen=True)
class AngleGeometry:
    start: tuple
    baseline_end: tuple
    inclined_end: tuple
    baseline_run: float
    inclined_run: float
    angle_degrees: float
    axis: tuple

    @property
    def segments(self):
        return ((self.start, self.inclined_end),)


def angle_geometry(start, baseline_run, angle_degrees, *, inclined_run=None,
                   axis=(1.0, 0.0)):
    """Build the same projected reaches as Rampa-Pte using a degree angle.

    The reference's signed run chooses left/right. The inclined reach is a
    positive projection onto that reference, not the length along the line.
    Positive angles rise along the axis's positive perpendicular on either
    horizontal side; negative angles fall. A zero angle creates one line
    on the temporary reference axis, and a vertical angle is outside this definition.
    """
    start = _point(start)
    axis = _from_slope(slope._axis, axis)
    baseline_run = slope._number(
        baseline_run, "The reference horizontal length must be finite and nonzero.")
    if baseline_run == 0:
        raise ValueError("The reference horizontal length must be finite and nonzero.")
    angle_degrees = validate_angle(angle_degrees)
    if inclined_run is None:
        inclined_run = abs(baseline_run)
    inclined_run = slope._number(
        inclined_run, "The inclined horizontal length must be finite and greater than zero.")
    if inclined_run <= 0:
        raise ValueError("The inclined horizontal length must be finite and greater than zero.")
    rise = _angle_rise(inclined_run, angle_degrees)
    signed_run = math.copysign(inclined_run, baseline_run)
    baseline_end = _endpoint(start, baseline_run, 0.0, axis)
    inclined_end = _endpoint(start, signed_run, rise, axis)
    return AngleGeometry(start, baseline_end, inclined_end, baseline_run,
                         inclined_run, angle_degrees, axis)


class AddAngleLinesCommand(slope.AddSlopeCommand):
    """Reuse Rampa-Pte's atomic native-line insertion and undo lifecycle."""

    name = "Angle line"

    def __init__(self, document, start, baseline_run, angle_degrees, *,
                 inclined_run=None, axis=(1.0, 0.0)):
        _check_modelspace(document)
        self.geometry = angle_geometry(start, baseline_run, angle_degrees,
                                       inclined_run=inclined_run, axis=axis)
        self._drawing = document.doc
        self.layer = document.doc.header.get("$CLAYER", "0")
        _from_slope(slope._check_layer, document, self.layer)
        self.space(document)
        self.entities = tuple(Line.new(dxfattribs={"start": first, "end": last})
                              for first, last in self.geometry.segments)
        for entity in self.entities:
            cad_actions.dress_new_entity(document, entity, self.layer)
        self._applied = self._ever_applied = False

    def _check_drawing(self, document):
        if document.doc is not self._drawing:
            raise ValueError("Create the angle line in its original Model drawing.")

    def do(self, document):
        return _from_slope(super().do, document)

    def undo(self, document):
        return _from_slope(super().undo, document)


def add_angle_lines(document, start, baseline_run, angle_degrees, *,
                    inclined_run=None, axis=(1.0, 0.0)):
    return AddAngleLinesCommand(document, start, baseline_run, angle_degrees,
                                inclined_run=inclined_run, axis=axis)
