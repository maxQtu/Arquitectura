# SPDX-License-Identifier: GPL-3.0-or-later
"""Vallado layer/mesh components, leaf dimensions and spiral post."""
from types import SimpleNamespace

import pytest

from arquitectura.railings import Railing, layer_for
from arquitectura.section_visibility import railing_components
from arquitectura.spiral_stairs import SpiralSettings, SpiralStair
from arquitectura.carpentry_schedule import leaf_fractions


def test_vallados_go_to_their_own_layer():
    assert layer_for('peto') == 'ARQ-VALLADOS'
    assert layer_for('torsion') == 'ARQ-VALLADOS'
    assert layer_for('tipo') == 'ARQ-BARANDILLAS'


def test_torsion_components_are_mesh_not_bars():
    rail = Railing(((0, 0), (5, 0)), 'torsion', 2.0, .05, 2.0).checked(1.0)
    kinds = [kind for *_, kind, _tops in railing_components((rail,), 1.0)]
    assert 'mesh' in kinds and 'bar' not in kinds


def test_section_mesh_lines_are_segments():
    from arquitectura.section_visibility import rail_geometry
    rail = Railing(((0, 2), (5, 2)), 'torsion', 2.0, .05, 2.0).checked(1.0)
    cut = SimpleNamespace(side=1, length=6., xy=lambda v, f=1.: v)
    _, back, _ = rail_geometry(SimpleNamespace(railings=(rail,)), cut, 1., 0.)
    mesh = [lines for kind, lines, _ in back if kind == 'mesh'][0]
    assert mesh and all(len(line) == 2 and len(line[0]) == 2 for line in mesh)


def test_leaf_fractions():
    item = lambda style: SimpleNamespace(family='P', custom_model=None,
                                         key=('P', 'X', style))
    assert leaf_fractions(item('interior')) == (0., 1.)
    assert leaf_fractions(item('interior_double')) == (0., .5, 1.)
    assert leaf_fractions(item('entrance_fixed')) == (0., .65, 1.)


def test_spiral_post_radius_and_extension():
    settings = SpiralSettings(post_radius_m=.08).checked()
    assert settings.walking_radius_m == (.08 + settings.radius_m) / 2
    with pytest.raises(ValueError):
        SpiralSettings(post_radius_m=2.).checked()
    from ezdxf.math import Matrix44
    stair = SpiralStair(settings, 0., 1., Matrix44())
    solids = list(stair.solids(0., 3.))
    assert solids[-1][2] == 4.0            # +1 m without railing
    railed = SpiralStair(SpiralSettings(railing_kind='tipo',
                                        railing_height_m=1.1).checked(),
                         0., 1., Matrix44())
    assert list(railed.solids(0., 3.))[-1][2] == pytest.approx(4.1)


def test_listones_separadores_en_seccion_alzado_e_isometrica():
    # Real slats: 30 mm pieces, 70 mm clear, full height, no posts/rails.
    # The generic bay model merged them into a solid panel whose outline
    # was all a section showed.
    rail = Railing(((0, 2), (3, 2)), 'listones', 1.0, .10, .10).checked(1.0)
    comps = list(railing_components((rail,), 1.0))
    assert len(comps) == 30
    assert all(kind == 'frame' and (low, high) == (0., 1.0)
               for _r, _poly, low, high, kind, _tops in comps)
    xs = sorted((min(x for x, _y in poly), max(x for x, _y in poly))
                for _r, poly, _lo, _hi, _k, _tops in comps)
    assert xs[0] == pytest.approx((.035, .065), abs=1e-9)
    assert xs[1][0] - xs[0][1] == pytest.approx(.07, abs=1e-9)
    from arquitectura.section_visibility import rail_geometry
    from arquitectura.planar_geometry import Cut
    # Behind the cut: every slat outline, not one panel rectangle.
    _detail, back, _cuts = rail_geometry(
        SimpleNamespace(railings=(rail,)), Cut((-1, 0), (4, 0)), 1., 0.)
    lines = [line for _kind, group, _faces in back for line in group]
    verticals = sorted({round(a[0], 3) for a, b in lines if a[0] == b[0]})
    assert len(verticals) == 60
    # Cut through a slat: its 100 mm depth is cut; through a gap: nothing.
    detail, _back, cuts = rail_geometry(
        SimpleNamespace(railings=(rail,)), Cut((.05, -1), (.05, 4)), 1., 0.)
    assert detail and len(cuts) == 1
    assert cuts[0][1] - cuts[0][0] == pytest.approx(.10, abs=1e-9)
    detail, _back, cuts = rail_geometry(
        SimpleNamespace(railings=(rail,)), Cut((.10, -1), (.10, 4)), 1., 0.)
    assert not detail and not cuts
    # Elevation: the same separate slats.
    import ezdxf
    from arquitectura.railings import project_railings
    doc = ezdxf.new(); doc.header['$INSUNITS'] = 6
    placement = project_railings(doc, (rail,), 1., (1, 0), (0, 1))
    strokes = placement.symbol.strokes
    verticals = sorted({round(a[0], 3) for a, b in strokes if a[0] == b[0]})
    assert len(verticals) == 60
    assert max(y for a, b in strokes for _x, y in (a, b)) == pytest.approx(1.)


def test_torsion_sectioned_keeps_post_verticals():
    # Cut crossing the fence: the see-through mesh face occluded the
    # post verticals, leaving only the diagonal mesh column open.
    import ezdxf
    from arquitectura.automatic_elevations import Source
    from arquitectura.planar_geometry import Cut
    from arquitectura.sections import build_section
    from arquitectura.slabs import Slab
    rail = Railing(((0, 0), (0, 5)), 'torsion', 2., .05, 2.).checked(1.)
    floor = Source('B', 'Planta', 1., height_m=3., slab_m=.3,
                   railings=(rail,),
                   slabs=(Slab(((0., 0.), (6., 0.), (6., 5.), (0., 5.)),
                               thickness_m=.3).checked(),))
    doc = ezdxf.new('R2018'); doc.units = 6
    section = build_section(SimpleNamespace(doc=doc, path=None), (floor,),
                            Cut((-1, 2), (7, 2)), extras=(((), None),))
    verticals = {(round(a[0], 3), round(min(a[1], b[1]), 3),
                  round(max(a[1], b[1]), 3))
                 for a, b, _layer in section.lines
                 if abs(a[0] - b[0]) < 1e-9 and abs(a[1] - b[1]) > 1.}
    assert (0.0, 0.3, 2.3) in verticals
    assert (0.05, 0.3, 2.3) in verticals
