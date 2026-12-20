# SPDX-License-Identifier: GPL-3.0-or-later
"""Hip lines must show in elevations of a roof on an inclined slab.

Regression: draw_inclined_roof displaced each hip endpoint to the rim
miter and took its height from the first face containing the segment
midpoint. With unequal pitches the two skins sit at different heights
at the miter, so the line could sink below the other skin and the
visibility solver occluded it: in the test house the East elevation
lost its left hip and the West elevation lost both, leaving the tile
hatch floating without a silhouette, while the flat slab was correct.
"""
from dataclasses import dataclass, field
from types import SimpleNamespace

import ezdxf
import pytest

from arquitectura.automatic_elevations import basis
from arquitectura.independent_views import spatial_drawing
from arquitectura.roof_elevations import RoofSource
from arquitectura.roofs import _edges
from arquitectura.selected_roof_geometry import geometry


def _hip_lines(inclined_slab_m, orientation, slopes):
    points = ((0., 0.), (10., 0.), (10., 8.), (0., 8.))
    roof = RoofSource(
        geometry(points, slopes),
        tuple(_edges(points)),
        roof_type=5,
        inclined_slab_m=inclined_slab_m,
        tile_hatch=True,
        openings=(),
    )

    @dataclass(frozen=True)
    class Source:
        roof: object
        roofs: tuple = ()
        railings: tuple = ()
        slabs: tuple = ()
        walls: tuple = ()
        pillars: tuple = ()
        closures: tuple = ()
        foundations: tuple = ()
        spirals: tuple = ()
        stairs: tuple = ()
        ramps: tuple = ()
        spiral_rise_m: object = None
        factor: float = 1.
        height_m: float = 0.
        base_m: float = 3.
        top_m: float = 3.
        slab_depth_m: float = .3
        holes: tuple = ()
        scene: object = field(
            default_factory=lambda: SimpleNamespace(tolerance=1e-7))
        connections_enabled: bool = True

    document = SimpleNamespace(doc=ezdxf.new("R2018"))
    building = SimpleNamespace(sources=(Source(roof=roof),))
    u, d = basis(orientation)
    visible, tiles, _ = spatial_drawing(
        document, building,
        lambda p: (p[0] * u[0] + p[1] * u[1],
                   p[0] * d[0] + p[1] * d[1], p[2]))
    assert tiles  # tile hatch still drawn
    # Long diagonals are the two hip lines of the silhouette.
    return [segment for segment in visible
            if abs(segment[1][0] - segment[0][0]) > .5
            and abs(segment[1][1] - segment[0][1]) > .2]


@pytest.mark.parametrize("orientation", ["Norte", "Sur", "Este", "Oeste"])
@pytest.mark.parametrize("slopes", [(40., 20., 40., 20.),
                                    (20., 40., 20., 40.),
                                    (30., 30., 30., 30.)])
def test_hips_visible_on_inclined_slab(orientation, slopes):
    hips = _hip_lines(.3, orientation, slopes)
    assert len(hips) == 2
    # Both hips meet the eave at the same height: no sunk or doubled line.
    feet = sorted(min(a[1], b[1]) for a, b in hips)
    assert feet[1] - feet[0] < 1e-6


@pytest.mark.parametrize("orientation", ["Norte", "Sur", "Este", "Oeste"])
def test_hips_visible_on_flat_slab(orientation):
    assert len(_hip_lines(0., orientation, (40., 20., 40., 20.))) == 2
