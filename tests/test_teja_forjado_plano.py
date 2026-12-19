# SPDX-License-Identifier: GPL-3.0-or-later
"""Tile strokes must show on a roof supported by a flat slab.

Regression: spatial_drawing placed the strokes at tile_depth=0 for flat
slabs while draw_level_roof masks the roof with its 10 cm tile skin, so
every stroke was occluded and automatic elevations showed no tile hatch.
"""
from dataclasses import dataclass, field
from types import SimpleNamespace

import ezdxf

from arquitectura.independent_views import spatial_drawing
from arquitectura.roof_elevations import RoofSource
from arquitectura.roofs import _edges
from arquitectura.selected_roof_geometry import geometry


def _tiles(inclined_slab_m, tile_hatch=True):
    points = ((0., 0.), (10., 0.), (10., 8.), (0., 8.))
    roof = RoofSource(
        geometry(points, (30., 30., 30., 30.)),
        tuple(_edges(points)),
        roof_type=5,
        inclined_slab_m=inclined_slab_m,
        tile_hatch=tile_hatch,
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
        scene: object = field(default_factory=lambda: SimpleNamespace(tolerance=1e-7))
        connections_enabled: bool = True

    source = Source(roof=roof)
    document = SimpleNamespace(doc=ezdxf.new("R2018"))
    building = SimpleNamespace(sources=(source,))
    # South elevation projection.
    _, tiles, _ = spatial_drawing(
        document, building, lambda p: (p[0], -p[1], p[2]))
    return tiles


def test_tile_hatch_visible_on_flat_slab():
    assert len(_tiles(0.)) > 0


def test_tile_hatch_visible_on_inclined_slab():
    assert len(_tiles(.3)) > 0


def test_no_tile_hatch_when_disabled():
    assert _tiles(0., tile_hatch=False) == ()
