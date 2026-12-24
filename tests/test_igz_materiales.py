# SPDX-License-Identifier: GPL-3.0-or-later
"""Materiales IGZ: metal, hormigón, roble en listones/peldaños/hojas."""
from types import SimpleNamespace

from arquitectura.igz_building import (
    CONCRETE_MEMBER, CONCRETE_PNG, MATERIALS, MESH_MEMBER, OAK_MEMBER,
    OAK_PNG, PAVEMENT_MEMBER, PAVEMENT_PNG, ROOF_TILES_MEMBER,
    ROOF_TILES_PNG, TEXTURES, Part, prism, railing_parts, to_native)
from arquitectura.railings import Railing


def _native(parts):
    row = SimpleNamespace(name='Nivel 0', elevation=0.0)
    return [to_native(p, row, lambda xy: xy)[0] for p in parts]


def test_barrotes_metalicos():
    parts = railing_parts(Railing(((0., 0.), (3., 0.)), 'tipo', 1.0, .05, .10), 1.0, 0.0, 'M1')
    assert [p.material for p in parts] == ['metal']
    group = _native(parts)[0]
    assert all(f['color'] == MATERIALS['metal'][0] for f in group['faces'])
    assert not any('texture' in f for f in group['faces'])


def test_listones_roble():
    parts = railing_parts(Railing(((0., 0.), (2., 0.)), 'listones', 1.0, .10, .10), 1.0, 0.0, 'M2')
    assert [p.material for p in parts] == ['oak']
    group = _native(parts)[0]
    assert all(f['texture']['embed'] == OAK_MEMBER for f in group['faces'])
    assert OAK_PNG[:8] == b'\x89PNG\r\n\x1a\n'


def test_torsion_metalica_con_malla():
    parts = railing_parts(Railing(((0., 0.), (4., 0.)), 'torsion', 2.0, .05, .10), 1.0, 0.0, 'M3')
    assert {p.material for p in parts} == {'metal'}
    groups = _native(parts)
    mesh_faces = [f for g in groups for f in g['faces']
                  if f.get('texture', {}).get('embed') == MESH_MEMBER]
    assert mesh_faces
    assert all(f['color'] == MATERIALS['metal'][0] for f in mesh_faces)


def test_pilar_redondo_hormigon():
    ring = ((.2, .2), (-.2, .2), (-.2, -.2), (.2, -.2))
    part = prism('pillars', 'P1', ring, 0.0, 3.0, curved=True, material='concrete')
    group = _native([part])[0]
    assert all(f['texture']['embed'] == CONCRETE_MEMBER for f in group['faces'])
    assert CONCRETE_PNG[:8] == b'\x89PNG\r\n\x1a\n'
    assert set(TEXTURES) == {MESH_MEMBER, CONCRETE_MEMBER, OAK_MEMBER,
                             PAVEMENT_MEMBER, ROOF_TILES_MEMBER}
    # Rectangular pillar without material stays plain.
    plain = _native([Part('pillars', 'P2', part.faces)])[0]
    assert not any('color' in f or 'texture' in f for f in plain['faces'])


def test_carpinteria_ventana_metalica_y_vidrio():
    from types import SimpleNamespace as NS
    from arquitectura.axis_walls import AxisWall
    from arquitectura.igz_building import carpentry_parts
    wall = AxisWall('M1', (0., 0.), (4., 0.), .30)
    op = NS(opening_id='V1', catalog_command='', custom_model=None,
            kind='window', width=1.2, sill_m=.9, height_m=1.2,
            frame_width=.06, frame_depth=.08, leaf_thickness=.04,
            station=.5, side=0)
    parts = carpentry_parts(wall, op, 1.0, 0.0, 2.7)
    frames = [p for p in parts if not p.glass]
    panes = [p for p in parts if p.glass]
    assert frames and all(p.material == 'metal' for p in frames)
    assert panes and all(p.material == '' for p in panes)
    groups = _native(parts)
    metal = [g for g, p in zip(groups, parts) if not p.glass]
    assert all(f['color'] == MATERIALS['metal'][0]
               for g in metal for f in g['faces'])
    glass = [g for g, p in zip(groups, parts) if p.glass]
    assert all(f.get('opacity') == .30 for g in glass for f in g['faces'])


def test_carpinteria_puerta_marco_metalico_hoja_roble():
    from types import SimpleNamespace as NS
    from arquitectura.axis_walls import AxisWall
    from arquitectura.igz_building import carpentry_parts
    wall = AxisWall('M1', (0., 0.), (4., 0.), .30)
    op = NS(opening_id='P1', catalog_command='', custom_model=None,
            kind='door', width=.9, sill_m=0., height_m=2.1,
            frame_width=.06, frame_depth=.09, leaf_thickness=.04,
            station=.5, side=0)
    parts = carpentry_parts(wall, op, 1.0, 0.0, 2.7)
    leaf = [p for p in parts if 'hoja' in p.id]
    frames = [p for p in parts if 'hoja' not in p.id]
    assert leaf and all(p.material == 'oak' for p in leaf)
    groups = _native(parts)
    leaf_groups = [g for g, p in zip(groups, parts) if 'hoja' in p.id]
    assert all(f['texture']['embed'] == OAK_MEMBER
               for g in leaf_groups for f in g['faces'])
    assert frames and all(p.material == 'metal' for p in frames)


def test_caracol_vastago_metalico_peldanos_roble():
    from ezdxf.math import Matrix44
    from arquitectura.igz_building import spiral_parts
    from arquitectura.spiral_stairs import SpiralSettings, SpiralStair
    stair = SpiralStair(SpiralSettings().checked(), 0., 1., Matrix44())
    parts = spiral_parts(stair, 1.0, 0.0, 3.0, 'C1')
    assert len(parts) == stair.settings.steps + 1
    assert all(p.material == 'oak' for p in parts[:-1])
    assert parts[-1].material == 'metal'
    groups = _native(parts)
    assert all(f['texture']['embed'] == OAK_MEMBER
               for g in groups[:-1] for f in g['faces'])
    assert all(f['color'] == MATERIALS['metal'][0]
               and 'texture' not in f for f in groups[-1]['faces'])


def test_forjado_plano_pavimento_solo_cara_superior():
    ring = ((0., 0.), (4., 0.), (4., 3.), (0., 3.))
    part = prism('slabs', 'F1', ring, 2.7, 3.0, top_material='pavement')
    group = _native([part])[0]
    textured = [f for f in group['faces'] if 'texture' in f]
    plain = [f for f in group['faces'] if 'texture' not in f]
    assert textured and plain
    assert all(f['texture'] == {'embed': PAVEMENT_MEMBER, 'sw': 1.20, 'sh': 1.20}
               for f in textured)
    # Textured faces are exactly the horizontal top cap at z=3.
    assert all(all(v[2] == 3.0 for v in f['vertices']) for f in textured)
    assert PAVEMENT_PNG[:8] == b'\x89PNG\r\n\x1a\n'


def test_faldon_cubierta_tejas_solo_cara_superior():
    ring = ((0., 0.), (4., 0.), (4., 3.), (0., 3.))
    slope = lambda p: 3.0 + .3 * p[1]
    part = prism('roofs', 'C1', ring, slope, lambda p: slope(p) + .10,
                 top_material='roof_tiles')
    group = _native([part])[0]
    textured = [f for f in group['faces'] if 'texture' in f]
    plain = [f for f in group['faces'] if 'texture' not in f]
    assert textured and plain
    assert all(f['texture']['embed'] == ROOF_TILES_MEMBER for f in textured)
    assert all(f['texture']['sw'] == 1.40 for f in textured)
    # Top cap sits 10 cm (vertical) above the slope plane.
    assert all(abs(v[2] - slope(v) - .10) < 1e-9
               for f in textured for v in f['vertices'])
    assert ROOF_TILES_PNG[:8] == b'\x89PNG\r\n\x1a\n'


def test_escalera_huella_y_contrahuella_pavimento():
    from arquitectura.igz_building import panel
    # Peldaño: huella 28 cm, contrahuella 17 cm, ancho 1 m, canto 20 cm.
    ring = ((0., .5), (.28, .5), (.28, -.5), (0., -.5))
    part = panel('stairs', 'E1', ring, (-.20, -.03, -.03, -.20), .17,
                 step_material='pavement')
    group = _native([part])[0]
    textured = [f for f in group['faces'] if 'texture' in f]
    plain = [f for f in group['faces'] if 'texture' not in f]
    assert all(f['texture']['embed'] == PAVEMENT_MEMBER for f in textured)
    # Huella: tapa superior a z=.17. Contrahuella: cara vertical en x=0.
    assert any(all(v[2] == .17 for v in f['vertices']) for f in textured)
    assert any(all(v[0] == 0. for v in f['vertices']) for f in textured)
    # Costados (y=±.5), trasera (x=.28) e intradós quedan sin textura.
    assert plain
    assert not any(all(v[1] == .5 for v in f['vertices']) or all(v[1] == -.5 for v in f['vertices'])
                   for f in textured)
    assert not any(all(v[0] == .28 for v in f['vertices'])
                   for f in textured)


def test_descansillo_solo_huella_pavimento():
    from arquitectura.igz_building import panel
    ring = ((0., .5), (1., .5), (1., -.5), (0., -.5))
    part = panel('stairs', 'E2', ring, (-.20,) * 4, 0.,
                 step_material='pavement')
    group = _native([part])[0]
    textured = [f for f in group['faces'] if 'texture' in f]
    assert textured
    assert all(all(v[2] == 0. for v in f['vertices']) for f in textured)


def test_rampa_superficie_pavimento():
    from arquitectura.igz_building import panel
    ring = ((0., .5), (3., .5), (3., -.5), (0., -.5))
    tops = (0., .24, .24, 0.)
    part = panel('ramps', 'R1', ring, tuple(z - .2 for z in tops), tops,
                 step_material='pavement')
    group = _native([part])[0]
    textured = [f for f in group['faces'] if 'texture' in f]
    assert textured
    assert all(f['texture']['embed'] == PAVEMENT_MEMBER for f in textured)
    # La superficie inclinada lleva pavimento; los costados no.
    assert any(max(v[2] for v in f['vertices']) == .24
               and min(v[2] for v in f['vertices']) == 0.
               for f in textured)
    assert not any(all(v[1] == .5 for v in f['vertices']) or all(v[1] == -.5 for v in f['vertices'])
                   for f in textured)
