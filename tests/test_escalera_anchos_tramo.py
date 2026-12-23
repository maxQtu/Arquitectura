# SPDX-License-Identifier: GPL-3.0-or-later
import math
import pytest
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
    # Last tread of the wider return flight spans 1.40 m across, growing
    # outwards: inner face stays at y=0.7 (general width), outer at 2.1.
    last = pieces[-1][0]
    assert abs(min(y for _, y in last) - 0.7) < 1e-9
    assert abs(max(y for _, y in last) - 2.1) < 1e-9
    assert abs(stair.eye - 0.2) < 1e-9
    assert riser_count(stair) == 22


def test_widths_roundtrip_in_tags():
    segments = segments_for_widths(FLIGHTS, ROUTE, WIDTHS, .28, base_width=1.0)
    data = tags(segments, (0., 0.), (10, 10), 1.0, .28, .15, 2.8,
                flight_widths=WIDTHS)
    ins = SimpleNamespace(matrix44=lambda: Matrix44(),
                          dxf=SimpleNamespace(handle='1'))
    stair = stair_from_tags(ins, [SimpleNamespace(code=c, value=v) for c, v in data])
    assert stair.flight_widths == WIDTHS
    assert [n for _, _, n, _ in stair.flights] == [10, 10]


def test_plan_strokes_show_both_widths():
    segments = segments_for_widths(FLIGHTS, ROUTE, WIDTHS, .28, base_width=1.0)
    plan = StairPlan(segments, (10, 10), 1.0, .28, flight_widths=WIDTHS)
    strokes = plan.strokes('complete')
    ys = [p[1] for a, b, *_ in strokes for p in (a, b)]
    # Return flight centre y=1.2, width 1.4 anchored inside: outer y=2.1,
    # inner face of the first flight stays at y=0.5.
    assert math.isclose(max(ys), 2.1, abs_tol=1e-9)
    assert plan.offsets_for(0) == (0.5, 0.5)
    assert plan.offsets_for(1) == pytest.approx((0.5, 0.9))
    assert plan.route_widths()[0] == 1.0 and plan.route_widths()[-1] == 1.4


def test_three_flights_grow_outwards_not_into_eye():
    # C-shaped stair like the screenshot: east, south, west.
    route = (((0., 3.), (3.3, 3.)), ((3.3, 3.), (3.3, 0.)), ((3.3, 0.), (0., 0.)))
    flights = (((0., 3.), (2.8, 3.), 10, 0), ((3.3, 2.5), (3.3, 0.5), 7, 1),
               ((2.8, 0.), (0., 0.), 10, 2))
    widths = (1.4, 1.4, 1.0)
    segments = segments_for_widths(flights, route, widths, .28, base_width=1.0)
    plan = StairPlan(segments, (10, 7, 10), 1.0, .28, flight_widths=widths)
    # Inner faces fixed at general width; outer faces pushed out.
    assert plan.offsets_for(0) == pytest.approx((0.9, 0.5))  # outer north, inner south
    assert plan.offsets_for(1) == pytest.approx((0.9, 0.5))  # outer east, inner west
    assert plan.offsets_for(2) == (0.5, 0.5)
    strokes = plan.strokes('complete')
    xs = [p[0] for a, b, *_ in strokes for p in (a, b)]
    ys = [p[1] for a, b, *_ in strokes for p in (a, b)]
    assert math.isclose(max(ys), 3.9, abs_tol=1e-9)   # top flight grows north
    assert math.isclose(max(xs), 4.2, abs_tol=1e-9)   # middle grows east
    assert math.isclose(min(ys), -0.5, abs_tol=1e-9)
    # Middle flight starts at the general-width landing edge.
    assert plan.flights[1][1] == (3.3, 2.5)


def test_railing_follows_outer_face():
    from arquitectura.stair_railings import paths
    stair = Stair(FLIGHTS, ROUTE, 1.0, .15, 2.8, Matrix44(), '1',
                  railing_side='both', flight_widths=WIDTHS)
    seen = [p for points, _, _ in paths(stair, 1., 0., 2.8) for p in points]
    # Outer railing of the wider return flight sits near y=2.1, inner near 0.7.
    assert max(p[1] for p in seen) > 2.0
    assert any(abs(p[1] - 0.725) < 1e-9 for p in seen)


def _red(strokes):
    return [(a, b) for a, b, color, *_ in strokes if color == 1]


def test_walking_line_and_arrow_centered_on_widened_flight_all_variants():
    # Return flight 1.40 m anchored inside: faces y=0.7 and y=2.1, so the
    # walking line and arrow sit at y=1.4, not on the stored y=1.2 axis.
    segments = segments_for_widths(FLIGHTS, ROUTE, WIDTHS, .28, base_width=1.0)
    plan = StairPlan(segments, (10, 10), 1.0, .28, flight_widths=WIDTHS)
    assert plan.centered_route()[-1] == pytest.approx((0., 1.4))
    for variant in ('complete', 'arrival'):
        red = _red(plan.strokes(variant))
        assert any(a == pytest.approx((3.5, 1.4)) and b == pytest.approx((0., 1.4))
                   for a, b in red)
        # Arrow tip at the centred end, wings symmetric about y=1.4.
        ys = sorted(p[1] for a, b in red for p in (a, b) if p[0] < .3 and p[1] > 1.)
        assert ys[0] == pytest.approx(2*1.4 - ys[-1])
    for variant in ('start', 'middle'):
        red = _red(plan.strokes(variant, cut=(1, 5)))
        # Route reaches the cut and the arrow tip is centred at y=1.4.
        assert any(b == pytest.approx((1.26, 1.4)) for _, b in red)
        assert not any(abs(p[1] - 1.2) < 1e-9 and p[0] < 3.3
                       for a, b in red for p in (a, b) if p[1] > 1.)
    # Stored route/flights stay on the general-width axis: regenerating
    # does not drift the inner face.
    data = tags(segments, (0., 0.), (10, 10), 1.0, .28, .15, 2.8,
                flight_widths=WIDTHS)
    ins = SimpleNamespace(matrix44=lambda: Matrix44(),
                          dxf=SimpleNamespace(handle='1'))
    stair = stair_from_tags(ins, [SimpleNamespace(code=c, value=v) for c, v in data])
    assert stair.route == ROUTE
    assert [v for a,b,_,_ in stair.flights for p in (a,b) for v in p] == pytest.approx(
        [v for a,b,_,_ in FLIGHTS for p in (a,b) for v in p])
