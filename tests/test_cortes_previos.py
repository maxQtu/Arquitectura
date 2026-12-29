# SPDX-License-Identifier: GPL-3.0-or-later
"""Generar en el maestro reconoce los cortes generados antes para DXF."""
import json

import ezdxf

from arquitectura.automatic_views_2d import (
    RECORD, SectionSpec, ViewOptions, previous_view_options,
    remember_view_options)


class _Doc:
    pass


def _shim(doc):
    fake = _Doc()
    fake.doc = doc
    fake.dirty = False
    return fake


def _views_dxf(path, master_name, options):
    """DXF de vistas mínimo con la receta que guarda la generación."""
    doc = ezdxf.new('R2018')
    recipe = {
        'elevations': list(options.elevations),
        'sections': [{'label': s.label, 'a': list(s.a), 'b': list(s.b),
                      'side': s.side, 'background': s.background,
                      'mass': s.mass} for s in options.sections],
        'isometrics': list(options.isometrics),
        'graphic': options.graphic, 'levels': options.levels}
    counts = ([[f'Alzado {o}', 3] for o in options.elevations]
              + [[f'Sección {s.label}', 5] for s in options.sections]
              + [[f'Isométrica {o}', 7] for o in options.isometrics])
    origins = {name: [0, 0] for name, _n in counts}
    data = {'version': 2, 'master': master_name, 'options': recipe,
            'trace_references': {}, 'counts': counts, 'origins': origins,
            'boxes': {}, 'titles': {}}
    raw = json.dumps(data)
    doc.rootdict.add_xrecord(RECORD).reset(
        [(1, raw[i:i + 200]) for i in range(0, len(raw), 200)])
    doc.saveas(path)


def test_previous_cuts_from_sibling_views_dxf(tmp_path):
    master = tmp_path / '_MASTER.dxf'
    ezdxf.new('R2018').saveas(master)
    options = ViewOptions(
        ('Norte', 'Este'),
        (SectionSpec('A-A', (1, 2), (1, 8), 1),
         SectionSpec('B-B', (0, 4), (9, 4), -1, background=False)),
        ('SE',), True, False)
    _views_dxf(tmp_path / '__VISTAS.dxf', '_MASTER.dxf', options)
    # Otro DXF de vistas de otro proyecto y uno cualquiera: se ignoran.
    _views_dxf(tmp_path / 'OTRO_VISTAS.dxf', 'OTRO.dxf',
               ViewOptions((), (SectionSpec('X-X', (0, 0), (1, 1)),), ()))
    ezdxf.new('R2018').saveas(tmp_path / 'B.dxf')

    found, sources = previous_view_options(master, ezdxf.readfile(master))
    assert sources == ('__VISTAS.dxf',)
    assert found.elevations == ('Norte', 'Este')
    assert found.isometrics == ('SE',)
    assert [s.label for s in found.sections] == ['A-A', 'B-B']
    assert found.sections[0].a == (1, 2)
    assert found.sections[1].side == -1
    assert found.sections[1].background is False
    assert found.levels is False


def test_previous_cuts_remembered_in_master(tmp_path):
    master = tmp_path / '_MASTER.dxf'
    doc = ezdxf.new('R2018')
    document = _shim(doc)
    options = ViewOptions(
        ('Sur',), (SectionSpec('C-C', (2, 0), (2, 6), 1),), ())
    remember_view_options(document, options)
    assert document.dirty
    doc.saveas(master)
    # Sin DXF de vistas al lado: los cortes viven en el maestro.
    found, sources = previous_view_options(master, ezdxf.readfile(master))
    assert sources == ('el plano maestro',)
    assert [s.label for s in found.sections] == ['C-C']
    assert found.elevations == ('Sur',)


def test_previous_cuts_none_when_nothing_generated(tmp_path):
    master = tmp_path / '_MASTER.dxf'
    ezdxf.new('R2018').saveas(master)
    found, sources = previous_view_options(master, ezdxf.readfile(master))
    assert found is None
    assert sources == ()
