# SPDX-License-Identifier: GPL-3.0-or-later
"""Materiales IGZ: metal, hormigón en pilares redondos y roble en listones."""
from types import SimpleNamespace

from arquitectura.igz_building import (
    CONCRETE_MEMBER, CONCRETE_PNG, MATERIALS, MESH_MEMBER, OAK_MEMBER,
    OAK_PNG, TEXTURES, Part, prism, railing_parts, to_native)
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
    assert set(TEXTURES) == {MESH_MEMBER, CONCRETE_MEMBER, OAK_MEMBER}
    # Rectangular pillar without material stays plain.
    plain = _native([Part('pillars', 'P2', part.faces)])[0]
    assert not any('color' in f or 'texture' in f for f in plain['faces'])
