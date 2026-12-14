# SPDX-License-Identifier: GPL-3.0-or-later
"""Native wall faces at a chosen distance from a LINE or ARC reference.

Distance is measured to the nearest new face, perpendicular to a line or
radially to an arc. The reference is only read; no persistent link is made.
"""
from __future__ import annotations

import math
import uuid

from ezdxf.entities import Arc

from . import actions, curvedjoins as cj, linework as lw


_SELECT = "Select a LINE or ARC as the parallel wall reference."
_DISTANCE = "The equidistant distance must be finite and zero or greater."
_RANGE = "Parallel wall geometry exceeds the supported numeric range."
_SIDE = "Choose a point away from the reference to set the parallel wall side."


def distance_value(value):
    """Accept a finite nonnegative distance, including a decimal comma."""
    try:
        if isinstance(value, bool):
            raise ValueError(_DISTANCE)
        result = float(str(value).replace(",", "."))
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(_DISTANCE) from exc
    if not math.isfinite(result) or result < 0:
        raise ValueError(_DISTANCE)
    return result


def reference_geometry(reference):
    """Read the current exact XY geometry without consulting or changing layers."""
    if reference is None or not getattr(reference, "is_alive", False):
        raise ValueError(_SELECT)
    if reference.dxftype() == "ARC":
        return cj._arc(reference)
    if reference.dxftype() != "LINE":
        raise ValueError(_SELECT)
    a, b = lw._line_points(reference)
    length = math.dist(a, b)
    epsilon = lw._epsilon((a, b), length)
    if not math.isfinite(length) or length <= epsilon:
        raise ValueError("The parallel wall reference must have a nonzero length.")
    axis = (b[0] - a[0]) / length, (b[1] - a[1]) / length
    return {"kind": "line", "start": a, "end": b, "length": length,
            "axis": axis, "normal": (-axis[1], axis[0]), "epsilon": epsilon}


def reference_info(document, reference):
    """Validate ownership, but allow a locked reference because it is read-only."""
    actions._check_modelspace(document)
    space = document.doc.modelspace()
    if (reference is None or not getattr(reference, "is_alive", False)
            or reference.doc is not document.doc
            or reference.dxf.get("owner") != space.block_record_handle):
        raise ValueError("Select entities in the current Model space.")
    return reference_geometry(reference)


def parallel_wall_side(reference, point):
    """For LINE, +1 is left; for ARC, +1 is radially outward."""
    info = reference_geometry(reference)
    point = lw._point(point)
    try:
        if info["kind"] == "line":
            offset = math.fsum((point[i] - info["start"][i]) * info["normal"][i]
                               for i in (0, 1))
        else:
            offset = math.dist(point, info["center"]) - info["radius"]
    except (ArithmeticError, ValueError) as exc:
        raise ValueError(_RANGE) from exc
    if not math.isfinite(offset):
        raise ValueError(_RANGE)
    if abs(offset) <= info["epsilon"]:
        raise ValueError(_SIDE)
    return 1 if offset > 0 else -1


def parallel_wall_geometry(reference, thickness, distance, side=1):
    """Return two exact face descriptions for both preview and insertion.

For a LINE, ``faces`` holds two endpoint pairs. For an ARC, each face is a
dict containing center, radius, start_angle, end_angle and sweep (degrees).
"""
    info = reference_geometry(reference)
    thickness = lw._length(thickness, "Wall thickness")
    distance = distance_value(distance)
    side = lw._side(side)
    try:
        far_distance = math.fsum((distance, thickness))
    except ArithmeticError as exc:
        raise ValueError(_RANGE) from exc
    if not math.isfinite(far_distance):
        raise ValueError(_RANGE)
    if info["kind"] == "line":
        def translated(point, offset):
            try:
                result = tuple(math.fsum((point[i], side * info["normal"][i] * offset))
                               for i in (0, 1))
            except (ArithmeticError, ValueError) as exc:
                raise ValueError(_RANGE) from exc
            if not all(math.isfinite(value) for value in result):
                raise ValueError(_RANGE)
            return result

        faces = tuple(tuple(translated(point, offset) for point in (info["start"], info["end"]))
                      for offset in (distance, far_distance))
        epsilon = max(info["epsilon"], lw._epsilon(tuple(p for face in faces for p in face),
                                                   info["length"]))
        if thickness <= epsilon:
            raise ValueError("The wall thickness is too small at this drawing scale.")
        for point, near, far in zip((info["start"], info["end"]), faces[0], faces[1]):
            measured_gap = math.dist(point, near)
            measured_width = math.dist(near, far)
            if ((distance > 0 and (measured_gap <= epsilon or abs(measured_gap - distance) > epsilon * 4))
                    or measured_width <= epsilon or abs(measured_width - thickness) > epsilon * 4):
                raise ValueError(_RANGE)
    else:
        radii = tuple(info["radius"] + side * offset for offset in (distance, far_distance))
        if not all(math.isfinite(radius) for radius in radii):
            raise ValueError(_RANGE)
        epsilon = max(info["epsilon"], max(radii) * 1e-9)
        if min(radii) <= epsilon:
            raise ValueError("The distance and thickness must leave a positive inner wall radius.")
        if thickness <= epsilon or abs(radii[1] - radii[0]) <= epsilon:
            raise ValueError("The wall thickness is too small at this drawing scale.")
        if (distance > 0 and abs(radii[0] - info["radius"]) <= epsilon
                or abs(abs(radii[1] - radii[0]) - thickness) > epsilon * 4):
            raise ValueError(_RANGE)
        if not all(math.isfinite(c + sign * radius) for radius in radii
                   for c in info["center"] for sign in (-1, 1)):
            raise ValueError(_RANGE)
        start = math.degrees(info["angle"]) % 360.0
        sweep = math.degrees(info["sweep"])
        faces = tuple({"center": info["center"], "radius": radius,
                       "start_angle": start, "end_angle": (start + sweep) % 360.0,
                       "sweep": sweep, "epsilon": epsilon} for radius in radii)
    return {"kind": info["kind"], "faces": faces, "reference": info,
            "distance": distance, "thickness": thickness, "side": side}


def parallel_wall_axis(reference, thickness, distance, side=1):
    """Return the centreline of a straight offset wall, without editing reference.

    Compute using the same validated faces as the legacy preview.  The new
    wall is always axis-driven; its two displayed faces lie at ``distance``
    and ``distance + thickness`` from the picked LINE.
    """
    geometry = parallel_wall_geometry(reference, thickness, distance, side)
    if geometry["kind"] != "line":
        raise ValueError("An ARC reference requires the curved-wall engine")
    near, far = geometry["faces"]
    start = tuple(math.fsum((near[0][i], far[0][i])) / 2 for i in (0, 1))
    end = tuple(math.fsum((near[1][i], far[1][i])) / 2 for i in (0, 1))
    if not all(math.isfinite(v) for v in (*start, *end)):
        raise ValueError(_RANGE)
    return start, end


class _OffsetWallCommand(lw._NativeCommand):
    """Check the read reference before first insertion, then keep native undo."""

    def __init__(self, document, reference, faces):
        super().__init__(document, "Parallel wall at distance", (), faces,
                         ("wall",), faces=faces)
        self.touches_blocks = False
        self.reference = reference
        self._reference_signature = lw._signature(reference, document.doc.dxfversion)
        self._inserted_once = False

    def do(self, document):
        if not self._inserted_once:
            reference_info(document, self.reference)
            if not lw._tags_equal(self._reference_signature,
                                  lw._signature(self.reference, document.doc.dxfversion)):
                raise ValueError("The selected geometry changed before the operation was applied.")
        super().do(document)
        self._inserted_once = True


def add_parallel_offset_wall(document, reference, thickness, distance, side=1):
    """Create a recognized native wall without changing the selected reference."""
    reference_info(document, reference)
    geometry = parallel_wall_geometry(reference, thickness, distance, side)
    if geometry["kind"] == "line":
        faces = lw.add_wall_faces(document, (geometry["faces"],)).faces
    else:
        wall_id = uuid.uuid4().hex
        faces = []
        for index, face in enumerate(geometry["faces"]):
            arc = Arc.new(dxfattribs={key: face[key] for key in (
                "center", "radius", "start_angle", "end_angle")})
            arc.dxf.layer = actions.LAYERS["wall"][0]
            lw._tag(arc, {"schema": 2, "type": "curved_face", "wall_id": wall_id, "face": index})
            cj._arc(arc)
            faces.append(arc)
    return _OffsetWallCommand(document, reference, faces)
