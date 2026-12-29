# SPDX-License-Identifier: GPL-3.0-or-later
"""Pasamanos de pared: eje separado de la pared, soportes y vistas."""
import math
from dataclasses import replace

import ezdxf

from arquitectura.railings import (
    Railing, aligned_centerline, handrail_plan_paths, handrail_supports,
    handrail_wall_points, project_railings, railing_data, AddRailing,
)


def handrail(points=((0, 0), (4, 0), (4, 3)), side=1, height=1.0,
             distance=.05, spacing=1.5):
    axis = aligned_centerline(points, 2 * distance, [side] * (len(points) - 1))
    return Railing(axis, "pasamanos", height, distance, spacing,
                   side=side).checked(1.0)


def test_axis_sits_5cm_from_wall_on_the_left_by_default():
    rail = handrail()
    # Drawn east then north along the wall: rail is left of travel.
    assert rail.points[0] == (0.0, .05)
    assert math.isclose(rail.points[1][0], 3.95)
    assert math.isclose(rail.points[1][1], .05)
    assert rail.points[2] == (3.95, 3.0)
    wall = handrail_wall_points(rail, 1.0)
    assert all(math.dist(a,b)<1e-9 for a,b in zip(wall,((0,0),(4,0),(4,3))))


def test_side_right_mirrors_across_the_wall():
    rail = handrail(side=-1)
    assert rail.points[0] == (0.0, -.05)
    assert math.dist(handrail_wall_points(rail, 1.0)[1], (4.0, 0.0)) < 1e-9


def test_supports_at_ends_bend_and_at_most_1_5m():
    rail = handrail()
    supports = handrail_supports(rail, 1.0)
    rail_pts = [p for p, _q in supports]
    assert rail_pts[0] == rail.points[0]
    assert rail_pts[-1] == rail.points[-1]
    assert rail.points[1] in rail_pts  # bend always gets a bracket
    for a, b in zip(rail_pts, rail_pts[1:]):
        assert math.dist(a, b) <= 1.5 + 1e-9
    # Every bracket reaches back to the wall line (5 cm away).
    for p, q in supports:
        assert math.isclose(math.dist(p, q), .05, abs_tol=.01)


def test_height_distance_and_spacing_are_editable():
    rail = handrail(height=.90, distance=.08, spacing=1.0)
    assert rail.height_m == .90 and rail.width_m == .08
    supports = handrail_supports(rail, 1.0)
    assert all(math.dist(a, b) <= 1.0 + 1e-9
               for (a, _), (b, _) in zip(supports, supports[1:]))
    edited = replace(rail, height_m=1.10).checked(1.0)
    assert edited.height_m == 1.10


def test_plan_paths_tube_outline_plus_bracket_plates():
    rail = handrail()
    paths = handrail_plan_paths(rail, 1.0)
    supports = handrail_supports(rail, 1.0)
    # Closed tube outline + one closed plate per bracket: never a
    # single loose axis line (that is what dev.110 drew).
    assert len(paths) == 1 + len(supports)
    assert all(closed for _path, closed in paths)
    outline = paths[0][0]
    # Tube drawn at its real 4 cm width around the axis (axis at
    # y=.05 on the first leg): both faces present, 3 and 7 cm from wall.
    ys = {round(y, 6) for _x, y in outline}
    assert .03 in ys and .07 in ys
    assert rail.points[0] not in outline  # no bare centreline
    # Every plate reaches from the tube back to the wall line and is
    # 6 cm wide, so brackets read at normal plan zoom.
    for plate, _closed in paths[1:]:
        assert len(plate) == 4
        assert min(math.dist(corner, q) for corner in plate
                   for _p, q in supports) <= .031
    first_plate = paths[1][0]
    assert math.isclose(math.dist(first_plate[0], first_plate[3]), .06,
                        abs_tol=1e-9)


def test_roundtrip_through_xdata_keeps_side():
    doc = ezdxf.new("R2018")
    doc.header["$INSUNITS"] = 6  # metres

    class FakeDoc:
        pass

    fake = FakeDoc()
    fake.doc = doc
    fake.dirty = False
    fake.modelspace = doc.modelspace
    # AddRailing only needs _check_modelspace + unit_factor on the doc.
    import arquitectura.railings as railings
    original_check = railings._check_modelspace
    railings._check_modelspace = lambda document: None
    try:
        command = AddRailing.__new__(AddRailing)
        # Build through the real constructor with a minimal document shim.
        class Doc:
            pass
        shim = Doc()
        shim.doc = doc
        shim.dirty = False
        # Command.space() from the host is stubbed in conftest; emulate it.
        AddRailing.space = lambda self, document: setattr(
            self, "_space", document.doc.modelspace())
        command = AddRailing(shim, handrail(side=-1))
        command.do(shim)
    finally:
        railings._check_modelspace = original_check
    entity = command.entity
    block = doc.blocks.get(entity.dxf.name)
    # Plan block holds the tube outline plus every bracket plate as
    # separate closed polylines, not one line.
    polylines = [e for e in block if e.dxftype() == "LWPOLYLINE"]
    assert len(polylines) == 1 + len(handrail_supports(handrail(side=-1), 1.0))
    assert all(e.closed for e in polylines)
    read = railing_data(entity, block, 1.0)
    assert read.kind == "pasamanos"
    assert read.side == -1
    assert read.height_m == 1.0 and read.width_m == .05
    assert read.spacing_m == 1.5


def test_elevation_projection_shows_tube_and_brackets():
    doc = ezdxf.new("R2018")
    doc.header["$INSUNITS"] = 6

    class Doc:
        pass

    shim = Doc()
    shim.doc = doc
    rail = handrail(points=((0, 0), (4, 0)))
    placement = project_railings(shim, (rail,), 1.0, (1.0, 0.0), (0.0, 1.0))
    assert placement is not None
    ys = sorted({round(y, 6) for seg in placement.symbol.strokes for _x, y in seg})
    assert 1.0 in ys          # top of the tube at the handrail height
    assert .96 in ys         # underside of the 4 cm tube
    assert min(ys) >= .80    # nothing reaches the floor: no posts/balusters


def test_catalog_preview_has_no_hatched_wall_band():
    # The card follows the other previews: plan strip (wall, plates,
    # tube) over the elevation, with no diagonal hatch band.
    from pathlib import Path
    source = (Path(__file__).parent.parent / "arquitectura"
              / "railing_catalog.py").read_text(encoding="utf-8")
    branch = source.split("command=='ARCHHANDRAIL'")[1].split("elif")[0]
    assert "range(14,182,8)" not in branch          # no hatch strokes
    assert "QRectF(8,4,174,7)" in branch            # wall in plan
    assert "QRectF(8,18,174,5)" in branch           # tube in plan
    assert "QRectF(8,48,174,7)" in branch           # tube in elevation
