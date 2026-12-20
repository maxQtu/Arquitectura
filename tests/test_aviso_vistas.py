import json
import os

import ezdxf

from arquitectura.automatic_views_2d import (
    RECORD, _sources_recipe, _stamp, views_changed)


def _views_doc(tmp_path, sources):
    doc = ezdxf.new('R2018')
    data = {'version': 2, 'master': 'maestro.dxf',
            'options': {'elevations': ['Norte'], 'sections': [],
                        'isometrics': [], 'graphic': True, 'levels': True},
            'counts': [['Alzado Norte', 3]],
            'origins': {'Alzado Norte': [0.0, 0.0]},
            'sources': sources}
    raw = json.dumps(data)
    doc.rootdict.add_xrecord(RECORD).reset(
        [(1, raw[i:i + 200]) for i in range(0, len(raw), 200)])
    return doc


def test_views_changed(tmp_path):
    master = tmp_path / 'maestro.dxf'
    ezdxf.new('R2018').saveas(master)
    target = tmp_path / 'vistas.dxf'
    sources = _sources_recipe({master: _stamp(master)}, target)
    doc = _views_doc(tmp_path, sources)
    assert views_changed(target, doc) is False
    # Touch with a different size/mtime: changed.
    with open(master, 'ab') as f:
        f.write(b'\n')
    os.utime(master, ns=(0, 123456789))
    assert views_changed(target, doc) is True


def test_views_changed_unknown_old_recipe_or_missing(tmp_path):
    target = tmp_path / 'vistas.dxf'
    doc = _views_doc(tmp_path, [])
    assert views_changed(target, doc) is None
    doc = _views_doc(tmp_path, [{'path': 'no-existe.dxf', 'size': 1,
                                 'mtime_ns': 1}])
    assert views_changed(target, doc) is None
    assert views_changed(target, ezdxf.new('R2018')) is None
