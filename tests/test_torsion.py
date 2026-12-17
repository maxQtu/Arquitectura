# SPDX-License-Identifier: GPL-3.0-or-later
"""Simple torsion fence: posts at ends/bends, bays of at most 2 m, mesh."""
import math

from arquitectura.railings import Railing, bays, mesh_segments


def test_posts_at_ends_and_bends_with_equal_bays():
    rail = Railing(((0, 0), (5, 0), (5, 3)), "torsion", 2.0, .05, 2.0).checked(1.0)
    spans = [(a, b) for _, a, b in bays((rail,), 1.0)]
    posts = [spans[0][0]] + [b for _, b in spans]
    assert posts[0] == (0.0, 0.0)
    assert (5.0, 0.0) in posts          # bend always gets a post
    assert posts[-1] == (5.0, 3.0)
    lengths = [math.dist(a, b) for a, b in spans]
    assert max(lengths) <= 2.0
    assert all(math.isclose(v, 5 / 3) for v in lengths[:3])  # equal, not 2+2+1
    assert lengths[3:] == [1.5, 1.5]


def test_mesh_diamonds_stay_inside_the_bay():
    segments = list(mesh_segments(0., 2., 0., 2., .10))
    assert len(segments) == 39  # 10 cm diamonds in a 2x2 bay
    for (x0, y0), (x1, y1) in segments:
        assert 0. <= x0 <= 2. and 0. <= x1 <= 2.
        assert 0. <= y0 <= 2. and 0. <= y1 <= 2.
        assert math.isclose(abs(x1 - x0), abs(y1 - y0))  # 45 degrees
    assert not list(mesh_segments(0., 0., 0., 2., .10))
