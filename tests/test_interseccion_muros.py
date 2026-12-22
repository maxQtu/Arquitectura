# SPDX-License-Identifier: GPL-3.0-or-later
"""Línea de intersección en la esquina entrante entre dos muros.

En una planta en L las caras exteriores de los dos muros se cruzan en un
punto que no es vértice de ninguno de los dos anillos ingletados; si un
pilar rellena la esquina, su arista nativa se suprimía como junta
coplanar en las vistas y quedaba dentro de ambas caras en el IGZ.
"""
from types import SimpleNamespace

from arquitectura.axis_walls import AxisWall
from arquitectura.igz_walls import native_group, wall_solid
from arquitectura.isometric import _Drawing, _prism, projector
from arquitectura.isometric_junctions import Volume, add_junctions

# Anillos ingletados de la esquina entrante de _Vivienda de Prueba
# (Nivel 0) y el pilar que la rellena, trasladados al origen.
WALL_A = ((7.15, 0.15), (0.0, 0.15), (-0.15, -0.15), (7.0, -0.15))
WALL_B = ((0.15, 0.0), (0.15, 6.15), (-0.15, 6.0), (-0.15, -0.15))
PILLAR = ((0.15, 0.15), (-0.25, 0.15), (-0.25, -0.25), (0.15, -0.25))
CORNER = (0.15, 0.15)


def test_vista_isometrica_dibuja_la_interseccion():
    rings = (WALL_A, WALL_B, PILLAR)
    drawing = _Drawing(projector('NE'))
    for ring in rings:
        _prism(drawing, ring, 0., 2.8)
    add_junctions(drawing, [Volume(r, 0., 2.8, thickness=.3) for r in rings])
    projected = projector('NE')((*CORNER, 0.))[::2]
    verticals = [s for s in drawing.visible()
                 if abs(s[0][0] - projected[0]) < .01
                 and abs(s[1][0] - projected[0]) < .01
                 and abs(s[1][1] - s[0][1]) > 2.]
    assert verticals


def test_igz_parte_las_caras_en_la_interseccion():
    wall_a = AxisWall('w_a', (7.0, 0.), (0., 0.), .3)
    wall_b = AxisWall('w_b', (0., 0.), (0., 6.0), .3)
    row = SimpleNamespace(name='Nivel 0', elevation=0.)
    for wall, ring, other in ((wall_a, WALL_A, WALL_B),
                              (wall_b, WALL_B, WALL_A)):
        shell = wall_solid(wall, ring, (), 1., 0., 2.8,
                           junction_rings=(other,))
        assert any(abs(p[0] - CORNER[0]) < 1e-6 and abs(p[1] - CORNER[1]) < 1e-6
                   for p in shell.creases)
        group, _volume = native_group(shell, row, lambda xy: xy)
        edges = [e for e in group['edges']
                 if all(abs(v - c) < 1e-6 for v, c in zip(e['a'], CORNER))
                 and all(abs(v - c) < 1e-6 for v, c in zip(e['b'], CORNER))]
        assert edges and not any(e.get('soft') for e in edges)
