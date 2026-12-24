# SPDX-License-Identifier: GPL-3.0-or-later
"""IGZ roof slab: flat support and inclined edge profiles.

Regression: changing a roof to 'forjado plano' exported only the tile
slopes (the horizontal supporting slab was missing), and changing the
edge type of an inclined slab had no effect in IngeTrazo because the
profile mesh was never exported.
"""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import ezdxf
import pytest

import arquitectura.roof_elevations as roof_elevations
from arquitectura.igz_building import prepare_level, to_native
from arquitectura.roof_elevations import RoofSource
from arquitectura.roofs import _edges
from arquitectura.selected_roof_geometry import geometry

POINTS = ((0., 0.), (10., 0.), (10., 8.), (0., 8.))
DATUM = 6.
DEPTH = .3


def _roof(**changes):
    roof = RoofSource(
        geometry(POINTS, (30.,) * 4),
        tuple(_edges(POINTS)),
        roof_type=5,
        support_known=True,
        openings=(),
    )
    return replace(roof, **changes)


def _parts(monkeypatch, roof):
    monkeypatch.setattr(roof_elevations, 'recognize',
                        lambda model, identify=False: iter((roof,)))
    doc = ezdxf.new('R2018')
    doc.units = 6
    path = Path('cubierta.dxf')
    row = SimpleNamespace(index=0, name='Cubierta', elevation=DATUM, handle='X')
    levels = SimpleNamespace(
        setup=SimpleNamespace(
            levels=[SimpleNamespace(slab_m=DEPTH, height_m=3.)],
            roof_slab_m=DEPTH),
        rows=[row], unsupported_scopes=set(), zone_context=None)
    work = SimpleNamespace(root_path=path, documents={path: doc})
    parts, issues, notes = prepare_level(
        None, row, work, 1.,
        SimpleNamespace(elements=('roofs', 'slabs'), include_nonplot=False),
        levels, ())
    # Every exported solid must pass the native IngeTrazo validation.
    for part in parts:
        to_native(part, row, lambda p: p)
    return parts, issues, notes


def _structure(parts):
    return [p for p in parts if 'acabado' not in p.id]


def _bounds(parts):
    verts = [v for p in parts for f in p.faces for v in f]
    return tuple((min(v[k] for v in verts), max(v[k] for v in verts))
                 for k in range(3))


def _volume(parts):
    total = 0.
    for part in parts:
        origin = part.faces[0][0]
        for face in part.faces:
            for i in range(1, len(face) - 1):
                a, b, c = face[0], face[i], face[i + 1]
                total += (
                    (a[0] - origin[0]) * ((b[1] - origin[1]) * (c[2] - origin[2])
                                           - (b[2] - origin[2]) * (c[1] - origin[1]))
                    + (a[1] - origin[1]) * ((b[2] - origin[2]) * (c[0] - origin[0])
                                             - (b[0] - origin[0]) * (c[2] - origin[2]))
                    + (a[2] - origin[2]) * ((b[0] - origin[0]) * (c[1] - origin[1])
                                             - (b[1] - origin[1]) * (c[0] - origin[0])))
    return total / 6.


def test_flat_roof_exports_supporting_slab(monkeypatch):
    parts, issues, _ = _parts(monkeypatch, _roof(inclined_slab_m=0.))
    support = [p for p in parts if 'forjado plano' in p.id]
    assert issues == []
    assert len(support) == 1
    assert _bounds(support) == ((0., 10.), (0., 8.), (DATUM - DEPTH, DATUM))
    assert _volume(support) == pytest.approx(10. * 8. * DEPTH)
    # The tile slopes still sit on top of it.
    assert any('acabado' in p.id for p in parts)


def test_flat_roof_stepped_edge_bands(monkeypatch):
    roof = _roof(inclined_slab_m=0., edge_profiles=((3, .1),) * 4)
    parts, issues, _ = _parts(monkeypatch, roof)
    support = [p for p in parts if 'forjado plano' in p.id]
    assert issues == []
    assert len(support) == 3
    # Lower band is inset by two setbacks on every side.
    assert _bounds(support[-1:]) == ((.2, 9.8), (.2, 7.8),
                                      (DATUM - DEPTH, DATUM - .2))
    assert _volume(support) < 10. * 8. * DEPTH


def test_flat_roof_chamfer_edge(monkeypatch):
    roof = _roof(inclined_slab_m=0., edge_profiles=((7, .15),) * 4)
    parts, issues, _ = _parts(monkeypatch, roof)
    support = [p for p in parts if 'forjado plano' in p.id]
    assert issues == []
    assert len(support) == 1
    bottom = [v for f in support[0].faces for v in f if v[2] == DATUM - DEPTH]
    assert min(v[0] for v in bottom) == pytest.approx(.15)
    assert max(v[0] for v in bottom) == pytest.approx(9.85)
    assert 0. < _volume(support) < 10. * 8. * DEPTH


def test_inclined_stepped_edge_changes_structure(monkeypatch):
    straight, _, _ = _parts(monkeypatch, _roof(inclined_slab_m=.4))
    stepped, issues, notes = _parts(
        monkeypatch,
        _roof(inclined_slab_m=.4, inclined_edge_profiles=((3, .1),) * 4))
    assert issues == []
    assert any('remates de canto' in n for n in notes)
    bands = [p for p in stepped if 'forjado inclinado banda' in p.id]
    assert len(bands) == 12  # three bands over four slopes
    # The lowest band soffit is inset from the eaves, unlike the
    # straight vertical-cut structure.
    lowest = min(v[2] for p in bands for f in p.faces for v in f)
    soffit = [(v[0], v[1]) for p in bands for f in p.faces for v in f
              if v[2] < lowest + .01]
    assert min(x for x, _ in soffit) > 0.
    assert _bounds(_structure(stepped)) != _bounds(_structure(straight))


def test_inclined_return_edge_changes_structure(monkeypatch):
    straight, _, _ = _parts(monkeypatch, _roof(inclined_slab_m=.4))
    returned, issues, _ = _parts(
        monkeypatch,
        _roof(inclined_slab_m=.4, inclined_edge_profiles=((0, .12),) * 4))
    assert issues == []
    assert any('forjado inclinado banda' in p.id for p in returned)
    # The horizontal return removes material below the drop.
    assert _volume(_structure(returned)) < _volume(_structure(straight)) + 1.
    lowest = min(v[2] for p in _structure(returned) for f in p.faces for v in f)
    assert lowest > DATUM - .4


def _soffits(monkeypatch, roof, row):
    from arquitectura.igz_roof_support import soffits_by_row
    monkeypatch.setattr(roof_elevations, 'recognize',
                        lambda model, identify=False: iter((roof,)))
    doc = ezdxf.new('R2018')
    setup = SimpleNamespace(
        levels=[SimpleNamespace(height_m=3., slab_m=DEPTH)],
        roof_slab_m=DEPTH)
    return soffits_by_row(
        None, setup, [row], lambda r: (doc, 1.),
        SimpleNamespace(include_nonplot=False))


def test_flat_roof_walls_cut_at_flat_slab(monkeypatch):
    # Roof drawn in the floor above (floor mode) and as the ceiling of
    # its own level: in both, a flat-slab roof must not extend walls or
    # pillars through the slab up to the tile slopes.
    from arquitectura.axis_walls import AxisWall
    from arquitectura.igz_walls import wall_solid
    from arquitectura.level_roofs import joins_ceiling
    cases = (
        (SimpleNamespace(index=1, elevation=3. + DEPTH), {}),
        (SimpleNamespace(index=0, elevation=0.),
         {'level_mode': 'ceiling'}),
    )
    for row, extra in cases:
        flat = _soffits(monkeypatch, _roof(inclined_slab_m=0., **extra), row)
        assert flat == {}
        wall = AxisWall('w1', (5., 0.), (5., 8.), .3)
        shell = wall_solid(wall, wall.quad(), (), 1., 0., 3.,
                           soffit=flat.get(0))
        assert max(p[2] for f in shell.faces for p in f) == 3.
        # The inclined-slab roof still grows supports to its soffit.
        inclined = _soffits(
            monkeypatch, _roof(inclined_slab_m=DEPTH, **extra), row)
        assert inclined[0].z_at((5., 4.)) > 3.
    # The 2D views already only extend supports for inclined slabs.
    assert not joins_ceiling(_roof(inclined_slab_m=0.,
                                   level_mode='ceiling'))
    assert joins_ceiling(_roof(inclined_slab_m=DEPTH,
                               level_mode='ceiling'))
