# SPDX-License-Identifier: GPL-3.0-or-later
"""Straight ramp adapted to a closed polyline (retranqueo de ancho)."""
import math
from types import SimpleNamespace

import ezdxf
import pytest

OUTLINE = ((0., -1.), (10., -1.), (10., 1.), (3., 1.), (3., .4), (0., .4))
CORNERS = ((0., -1.), (10., -1.), (10., 1.), (0., 1.))


def _ramp():
    from arquitectura.ramprun import SectionRamp
    return SectionRamp(CORNERS, 1., .2, 'both', 1., True, '1', 'both',
                       factor=1., outline=OUTLINE)


def test_plan_outline_keeps_slope_and_route():
    from arquitectura.ramprun import ramp_geometry
    ramp = ramp_geometry((0., 0.), (10., 0.), 2., 1., 1.,
                         railing_side='both', handrail_side='both', outline=OUTLINE)
    assert ramp.footprint == OUTLINE
    assert ramp.percent == 10.
    assert ramp.arrow[0] == ((0., 0.), (10., 0.))
    # The step of the retranqueo is drawn, and the left rail follows it.
    assert ((3., 1.), (3., .4)) in ramp.outline
    assert any(abs(a[1] - .35) < 1e-9 and abs(b[1] - .35) < 1e-9
               for a, b in ramp.outline)


def test_outline_validation():
    from arquitectura.ramprun import validate_ramp_outline
    with pytest.raises(ValueError):
        validate_ramp_outline(((0., -1.), (11., -1.), (11., 1.), (0., 1.)), (0., 0.), (10., 0.))
    with pytest.raises(ValueError):
        validate_ramp_outline(((0., 2.), (10., 2.), (10., 3.), (0., 3.)), (0., 0.), (10., 0.))
    with pytest.raises(ValueError):
        validate_ramp_outline(((0., -1.), (10., 1.), (10., -1.), (0., 1.)), (0., 0.), (10., 0.))


def test_section_profile_and_background_follow_outline():
    from arquitectura.planar_geometry import Cut
    from arquitectura.section_ramps import ramp_profile
    ramp = _ramp()
    assert ramp.top_heights(0.) == (0., 1., 1., .3, .3, 0.)
    # Longitudinal cut at y=.7: material only in the wide zone (x>=3).
    cut = Cut((0., .7), (10., .7), 1)
    pieces, projection, rails = ramp_profile(
        ramp, cut, 1., 0., lambda p, z: (p[0], p[1], z), True)
    assert pieces and min(p[0] for piece in pieces for p in piece) >= 3. - 1e-9
    assert projection[1] and projection[2]
    assert any(abs(p[0] - 3.) < 1e-9 for stroke in projection[2] for p in stroke)
    assert rails


def test_rails_and_handrail_follow_retranqueo():
    from arquitectura.handrails import ramp_paths
    from arquitectura.section_ramps import ramp_rails
    ramp = _ramp()
    solids = [solid for group, _ in ramp_rails(ramp, OUTLINE, 0., axis=((0., 0.), (10., 0.)))
              for solid in group]
    assert any(abs(y - .375) < 1e-9 for ring, *_ in solids for _, y in ring)
    paths = tuple(ramp_paths(ramp, OUTLINE, 0., axis=((0., 0.), (10., 0.))))
    left = max(paths, key=lambda path: max(p[1] for p in path[0]))
    assert any(abs(p[1] - .325) < 1e-9 for p in left[0])
    assert math.isclose(left[1][-1][1], 1., abs_tol=1e-9)


def test_igz_panel_is_concave_with_slope_heights():
    from arquitectura.igz_building import panel
    ramp = _ramp()
    tops = ramp.top_heights(0.)
    part = panel('ramps', 'R1', OUTLINE, tuple(z - .2 for z in tops), tops,
                 step_material='pavement')
    zs = [v[2] for face in part.faces for v in face]
    assert max(zs) == 1. and min(zs) == -.2
    assert any(abs(v[0] - 3.) < 1e-9 and abs(v[1] - .4) < 1e-9
               for face in part.faces for v in face)


def _document():
    from core.commands import Command
    if not hasattr(Command, 'space'):
        def space(self, doc):
            self._space = doc.doc.modelspace()
            return self._space
        Command.space = space
    doc = ezdxf.new('R2018')
    doc.header['$INSUNITS'] = 6
    return SimpleNamespace(doc=doc, path=None, dirty=False)


def test_dxf_roundtrip_and_back_to_rectangular():
    from arquitectura.edit_flights import EditFlight, _settings
    from arquitectura.ramprun import AddRampRun, read_ramps
    document = _document()
    command = AddRampRun(document, (0., 0.), (10., 0.), 2., 1., 1.,
                         railing_side='both', handrail_side='both',
                         variant='arrival', outline=OUTLINE)
    command.do(document)
    ramp = next(read_ramps(document, command.entity))
    assert ramp.outline == OUTLINE
    assert ramp.footprint == OUTLINE
    # Removing the adaptation returns the rectangular ramp.
    model = next(read_ramps(document, command.entity, local=True))
    values = _settings(model, 1., False)
    assert values.outline == model.outline
    from dataclasses import replace
    edit = EditFlight(document, command.entity, model,
                      replace(values, outline=()), stair=False)
    edit.do(document)
    ramp = next(read_ramps(document, command.entity))
    assert ramp.outline == ()
    assert ramp.footprint == ramp.corners
