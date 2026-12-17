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
    kinds = [kind for *_, kind in railing_components((rail,), 1.0)]
    assert 'mesh' in kinds and 'bar' not in kinds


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
