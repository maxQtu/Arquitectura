# SPDX-License-Identifier: GPL-3.0-or-later
import math
from types import SimpleNamespace

from ezdxf.math import Matrix44

from arquitectura.intelligent_stairs import Stair, panels, riser_count, stair_from_tags, tags
from arquitectura.stair_plan import StairPlan, segments_for_widths

FLIGHTS = (((0., 0.), (2.8, 0.), 10, 0), ((2.8, 1.2), (0., 1.2), 10, 2))
ROUTE = (((0., 0.), (3.3, 0.)), ((3.3, 0.), (3.3, 1.2)), ((3.3, 1.2), (0., 1.2)))
WIDTHS = (1.0, 1.4)


def make_stair():
    return Stair(FLIGHTS, ROUTE, 1.0, .15, 2.8, Matrix44(), '1',
                 flight_widths=WIDTHS)


def test_panels_use_each_flight_width_same_tread_and_risers():
    stair = make_stair()
    pieces = list(panels(stair, 0., 2.8))
    first = [p for p in pieces if abs(p[1] - 2.8 / riser_count(stair)) < 1e-9]
    assert first and abs(max(y for _, y in first[0][0]) - min(y for _, y in first[0][0]) - 1.0) < 1e-9
    # Last tread of the wider return flight spans 1.40 m across.
    last = pieces[-1][0]
    assert abs(max(y for _, y in last) - min(y for _, y in last) - 1.4) < 1e-9
    assert riser_count(stair) == 22


def test_widths_roundtrip_in_tags():
    segments = segments_for_widths(FLIGHTS, ROUTE, WIDTHS, .28)
    data = tags(segments, (0., 0.), (10, 10), 1.0, .28, .15, 2.8,
                flight_widths=WIDTHS)
    ins = SimpleNamespace(matrix44=lambda: Matrix44(),
                          dxf=SimpleNamespace(handle='1'))
    stair = stair_from_tags(ins, [SimpleNamespace(code=c, value=v) for c, v in data])
    assert stair.flight_widths == WIDTHS
    assert [n for _, _, n, _ in stair.flights] == [10, 10]


def test_plan_strokes_show_both_widths():
    segments = segments_for_widths(FLIGHTS, ROUTE, WIDTHS, .28)
    plan = StairPlan(segments, (10, 10), 1.0, .28, flight_widths=WIDTHS)
    strokes = plan.strokes('complete')
    ys = [p[1] for a, b, *_ in strokes for p in (a, b)]
    # Return flight centre y=1.2 with width 1.4 reaches y=1.9.
    assert math.isclose(max(ys), 1.9, abs_tol=1e-9)
    assert plan.route_widths()[0] == 1.0 and plan.route_widths()[-1] == 1.4
