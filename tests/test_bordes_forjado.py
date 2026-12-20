# SPDX-License-Identifier: GPL-3.0-or-later
"""Flat-roof slab edge profiles: chamfer, drip and horizontal return."""
import pytest

from arquitectura.slabs import Slab, layers, bands, _checked_profile, entity_tags
from arquitectura.roof_slab_edges import checked, read

SQ = ((0., 0.), (4., 0.), (4., 3.), (0., 3.))


def slab(profile, depth=.3):
    return Slab(SQ, thickness_m=depth,
                edge_profiles=(profile, None, None, None)).checked()


def test_chamfer_slopes_full_depth():
    (top, bottom, lo, hi), = layers(slab((7, .15)), 1.)
    assert top[0] == (0., 0.) and bottom[0] == (0., .15)
    assert (lo, hi) == (.3, 0.)


def test_drip_is_bottom_setback():
    upper, lower = layers(slab((8, .05)), 1.)
    assert upper[1][0] == (0., 0.) and (round(upper[2],6), upper[3]) == (.28, 0.)
    assert lower[1][0] == (0., .05) and (lower[2], round(lower[3],6)) == (.3, .28)


def test_return_drops_then_returns():
    upper, lower = layers(slab((0, .12)), 1.)
    assert upper[1][0] == (0., 0.) and (upper[2], upper[3]) == (.12, 0.)
    assert lower[1][0] == (0., .12) and (lower[2], lower[3]) == (.3, .12)


def test_return_must_fit_depth():
    with pytest.raises(ValueError):
        layers(slab((0, .4)), 1.)


def test_stepped_unchanged():
    result = bands(slab((3, .1)), 1.)
    assert [round(lo, 3) for _, lo, _ in result] == [.1, .2, .3]
    assert result[-1][0][0] == (0., .2)


def test_profile_validation():
    assert _checked_profile(7, .15) == (7, .15)
    assert _checked_profile(8, .05) == (8, .05)
    assert _checked_profile(0, .12) == (0, .12)
    with pytest.raises(ValueError):
        _checked_profile(9, .1)
    with pytest.raises(ValueError):
        _checked_profile(7, 0.)


def test_dxf_tags_round_trip():
    class Tag:
        def __init__(self, code, value):
            self.code, self.value = code, value
    for profile in ((7, .15), (8, .05), (0, .12), (3, .1)):
        tags = [Tag(c, v) for c, v in
                ((1000, 'ROOF_SLAB_EDGE_V1'), (1070, profile[0]), (1040, profile[1]))]
        assert read(tags) == profile
    # Independent-slab tags keep the same (1070, 1040) encoding; None is (0, 0).
    tags = entity_tags(slab((7, .15)))
    assert (1070, 7) in tags and (1070, 0) in tags


def test_roof_checked_keeps_new_profiles():
    class Geometry:
        points = SQ
        holes = ()
    profiles = ((7, .15), (8, .05), (0, .12), None)
    assert checked(Geometry(), profiles, 1.) == profiles
