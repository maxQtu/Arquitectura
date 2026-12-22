# SPDX-License-Identifier: GPL-3.0-or-later
"""Barandillas y vallados en 3D en la exportación IGZ a IngeTrazo."""
import math
from types import SimpleNamespace

from arquitectura.igz_building import (
    MESH_MEMBER, MESH_PNG, railing_parts, to_native)
from arquitectura.railings import Railing


def _native(parts, base=3.0):
    row = SimpleNamespace(name='Planta 1', elevation=base)
    return [to_native(p, row, lambda xy: xy) for p in parts]


def _zs(parts):
    return [p[2] for part in parts for face in part.faces for p in face]


def test_tipo_posts_handrail_balusters_at_level():
    rail = Railing(((0., 0.), (4., 0.)), 'tipo', 1.0, .05, 2.0)
    parts = railing_parts(rail, 1.0, 3.0, 'A1')
    assert len(parts) == 1 and parts[0].kind == 'railings'
    assert min(_zs(parts)) == 3.0 and max(_zs(parts)) == 4.0
    group, volume = _native(parts)[0]
    assert volume > 0
    assert group['layer'] == 'Barandillas y vallados Planta 1'
    # Posts every <=2 m: bays at 0, 2 and 4 m plus balusters between them.
    xs = sorted({round(p[0], 3) for f in group['faces'] for p in f['vertices']})
    assert xs[0] < 0 and xs[-1] > 4  # post half-width past the ends
    assert len(group['faces']) > 100  # balusters are real geometry


def test_cristal_glass_pane_translucent():
    rail = Railing(((0., 0.), (2., 0.)), 'cristal', 1.0, .02, 1.0)
    parts = railing_parts(rail, 1.0, 0.0, 'B2')
    assert [p.glass for p in parts] == [False, True]
    glass_group, volume = _native(parts, 0.0)[1]
    assert volume > 0
    assert all(f.get('opacity') == .30 for f in glass_group['faces'])


def test_peto_solid_with_coping():
    rail = Railing(((0., 0.), (3., 0.)), 'peto', 1.0, .20, 2.0, coping='flat')
    parts = railing_parts(rail, 1.0, 0.0, 'C3')
    assert parts
    assert min(_zs(parts)) == 0.0
    assert max(_zs(parts)) > 1.0  # coping above the masonry head
    volume = sum(v for _g, v in _native(parts, 0.0))
    assert volume > 0.5  # solid parapet, not a shell of lines


def test_listones_slats():
    rail = Railing(((0., 0.), (2., 0.)), 'listones', 1.0, .10, .10)
    parts = railing_parts(rail, 1.0, 0.0, 'D4')
    assert len(parts) == 1
    assert max(_zs(parts)) == 1.0
    _group, volume = _native(parts, 0.0)[0]
    assert volume > 0


def test_torsion_posts_and_mesh_texture():
    rail = Railing(((0., 0.), (5., 0.)), 'torsion', 2.0, .05, 2.0)
    parts = railing_parts(rail, 1.0, 0.0, 'E5')
    assert [p.mesh for p in parts] == [False, True]
    assert max(_zs(parts)) == 2.0
    mesh_group, volume = _native(parts, 0.0)[1]
    assert volume > 0
    textured = [f for f in mesh_group['faces'] if 'texture' in f]
    assert textured, 'la malla debe llevar la textura PNG'
    for face in textured:
        assert face['texture']['embed'] == MESH_MEMBER
        assert face['texture']['sw'] == face['texture']['sh'] == .20
    # The PNG tile really carries transparency (cutout mesh, not a panel).
    assert MESH_PNG[:8] == b'\x89PNG\r\n\x1a\n'
    assert MESH_MEMBER.startswith('textures/') and MESH_MEMBER.endswith('.png')


def test_base_m_offsets_height():
    rail = Railing(((0., 0.), (2., 0.)), 'tipo', 1.0, .05, 2.0, base_m=.5)
    parts = railing_parts(rail, 1.0, 3.0, 'F6')
    assert min(_zs(parts)) == 3.5 and max(_zs(parts)) == 4.5


def test_units_factor_scales_plan_not_height():
    # Drawing in centimetres: 400 units = 4 m; height stays 1 m.
    rail = Railing(((0., 0.), (400., 0.)), 'tipo', 1.0, .05, 2.0)
    parts = railing_parts(rail, .01, 0.0, 'G7')
    xs = [p[0] for part in parts for face in part.faces for p in face]
    assert math.isclose(max(xs), 4.025, abs_tol=1e-6)
    assert max(_zs(parts)) == 1.0


def test_stair_components_balusters_and_glass():
    from arquitectura.igz_building import component_parts
    # Sloped top/bottom rails (solids) plus vertical balusters (bars),
    # as stair_railings.components yields them.
    ring = ((0., -.025), (3., -.025), (3., .025), (0., .025))
    solids = [(ring, (0.97, 2.47, 2.47, 0.97), (1.0, 2.5, 2.5, 1.0), True, True)]
    bars = [((float(k), 0., .06 + .5 * k), (float(k), 0., .97 + .5 * k))
            for k in (1, 2)]
    parts = component_parts([(solids, bars)], 'E1 escalera', 'tipo')
    assert len(parts) == 3 and all(p.kind == 'railings' for p in parts)
    assert all(v > 0 for _g, v in _native(parts, 0.0))
    assert max(_zs(parts)) == 2.5  # follows the flight pitch
    # Glass pane is the thin solid and travels translucide.
    pane = ((0., -.006), (3., -.006), (3., .006), (0., .006))
    glass_solids = [(ring, (0.03,) * 4, (0.06,) * 4, True, True),
                    (pane, (0.06, 1.56, 1.56, 0.06), (0.97, 2.47, 2.47, 0.97), True, True),
                    (ring, (0.97, 2.47, 2.47, 0.97), (1.0, 2.5, 2.5, 1.0), True, True)]
    parts = component_parts([(glass_solids, ())], 'E2 escalera', 'cristal')
    assert [p.glass for p in parts] == [False, True, False]
    assert all(v > 0 for _g, v in _native(parts, 0.0))


def test_handrail_follows_pitch():
    from arquitectura.igz_building import handrail_parts
    paths = [(((0., 0.), (3., 0.), (4., 0.)), ((0., 1.5), (1.5, 1.5)), .05)]
    parts = handrail_parts(paths, 1.0, 'E3 escalera')
    assert len(parts) == 2
    assert all(v > 0 for _g, v in _native(parts, 0.0))
    assert math.isclose(max(_zs(parts)), 2.5, abs_tol=1e-9)


def test_ramp_railing_and_handrail():
    from arquitectura.igz_building import component_parts, handrail_parts
    from arquitectura.section_ramps import ramp_rails
    from arquitectura.handrails import ramp_paths
    ramp = SimpleNamespace(railing_side='both', handrail_side='left',
                           railing_height_m=1.0, railing_kind='tipo',
                           rise_m=1.5, ends=(True, True))
    ring = ((0., 0.), (6., 0.), (6., 1.2), (0., 1.2))
    parts = component_parts(ramp_rails(ramp, ring, 0.0), 'R1 rampa', 'tipo')
    assert parts and all(v > 0 for _g, v in _native(parts, 0.0))
    assert math.isclose(max(_zs(parts)), 2.5, abs_tol=1e-9)
    hand = handrail_parts(ramp_paths(ramp, ring, 0.0), 1.0, 'R1 rampa')
    assert hand and all(v > 0 for _g, v in _native(hand, 0.0))
