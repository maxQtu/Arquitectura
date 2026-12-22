# SPDX-License-Identifier: GPL-3.0-or-later
"""Muros y pilares IGZ hasta la cara inferior del forjado inclinado."""
from types import SimpleNamespace

from arquitectura.axis_walls import AxisWall
from arquitectura.igz_building import soffit_prism, to_native
from arquitectura.igz_roof_support import Soffit
from arquitectura.igz_walls import native_group, wall_solid
from arquitectura.selected_roof_geometry import geometry

# Cubierta a cuatro aguas 10x8, pendiente 40 %: cumbrera a 1,6 m sobre el
# alero. Datum (cara superior del forjado en alero) 3,4; espesor 0,4, así
# que el intradós en alero queda a 3,0 = coronación plana del muro.
def _soffit():
    roof = geometry(((0., 0.), (10., 0.), (10., 8.), (0., 8.)), (40.,) * 4)
    return Soffit(((roof, 3.4, .4, 1.),))


def _zs(faces):
    return [p[2] for face in faces for p in face]


def test_soffit_height_at_eave_and_ridge():
    soffit = _soffit()
    assert abs(soffit.z_at((5., 0.)) - 3.0) < 1e-6
    assert abs(soffit.z_at((5., 4.)) - 4.6) < 1e-6
    assert soffit.z_at((20., 4.)) is None


def test_wall_grows_to_soffit_and_stays_closed():
    # Muro interior bajo la cumbrera, de alero a alero en Y.
    wall = AxisWall('w1', (5., 0.), (5., 8.), .3)
    shell = wall_solid(wall, wall.quad(), (), 1., 0., 3., soffit=_soffit())
    assert abs(max(_zs(shell.faces)) - 4.6) < .01
    row = SimpleNamespace(name='Nivel 1', elevation=0.)
    _group, volume = native_group(shell, row, lambda xy: xy)
    assert volume > 8 * .3 * 3  # más que el muro plano


def test_wall_outside_eaves_stays_flat():
    wall = AxisWall('w2', (12., 0.), (12., 8.), .3)
    shell = wall_solid(wall, wall.quad(), (), 1., 0., 3., soffit=_soffit())
    assert max(_zs(shell.faces)) == 3.


def test_pillar_grows_to_soffit():
    ring = ((4.85, 3.85), (5.15, 3.85), (5.15, 4.15), (4.85, 4.15))
    part = soffit_prism('pillars', 'p1', ring, 0., 3., _soffit())
    assert abs(max(_zs(part.faces)) - 4.6) < .01
    row = SimpleNamespace(name='Nivel 1', elevation=0.)
    _group, volume = to_native(part, row, lambda xy: xy)
    assert volume > .3 * .3 * 3


def test_pillar_partly_outside_eaves():
    ring = ((9.85, 3.85), (10.15, 3.85), (10.15, 4.15), (9.85, 4.15))
    part = soffit_prism('pillars', 'p2', ring, 0., 3., _soffit())
    zs = _zs(part.faces)
    assert min(zs) == 0. and 3. < max(zs) < 3.2
    row = SimpleNamespace(name='Nivel 1', elevation=0.)
    _group, volume = to_native(part, row, lambda xy: xy)
    assert volume > 0
