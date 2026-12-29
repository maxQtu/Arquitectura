# SPDX-License-Identifier: GPL-3.0-or-later
"""Capas IGZ organizadas en carpetas por nivel para IngeTrazo."""
from types import SimpleNamespace

from arquitectura.igz_building import KINDS, layer_name
from arquitectura.igz_walls import wall_layer


def _row(name):
    return SimpleNamespace(name=name, elevation=0.)


def test_capas_por_nivel():
    row = _row('Nivel 0')
    assert wall_layer(row) == 'Muros Nivel 0'
    assert layer_name('pillars', row) == 'Pilares Nivel 0'
    assert layer_name('stairs', row) == 'Escaleras Nivel 0'
    assert layer_name('railings', row) == 'Barandillas y vallados Nivel 0'
    # Same family on another level is a different (unique) layer.
    assert layer_name('pillars', _row('Nivel 1')) == 'Pilares Nivel 1'


def test_cubierta_en_su_carpeta_con_capa_cubierta():
    assert layer_name('roofs', _row('Cubierta')) == 'Cubierta'
    # A roof drawn on a normal level keeps its level in the name.
    assert layer_name('roofs', _row('Nivel 1')) == 'Cubiertas Nivel 1'
    # Other families on the roof level still belong to that folder.
    assert layer_name('pillars', _row('Cubierta')) == 'Pilares Cubierta'


def test_orden_familias_cubierta_al_final():
    assert list(KINDS) == ['pillars', 'slabs', 'carpentry', 'stairs',
                           'ramps', 'railings', 'roofs', 'ceilings']
