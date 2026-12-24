import json
import os

import ezdxf

from arquitectura.automatic_views_2d import (
    RECORD, _content_fingerprint, _sources_recipe, _stamp, views_changed)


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
    assert sources[0]['hash'].startswith('dxf-v1:')
    doc = _views_doc(tmp_path, sources)
    assert views_changed(target, doc) is False
    # A real edit is detected.
    drawing = ezdxf.readfile(master)
    drawing.modelspace().add_line((0, 0), (1, 1))
    drawing.saveas(master)
    assert views_changed(target, doc) is True


def test_resave_without_changes_does_not_warn(tmp_path):
    """Re-saving a plan (new dates/size/mtime, zoomed view) is not a change:
    opening a plan marks it dirty in the plugin, so a plain save used to
    trigger the out-of-date notice on every open."""
    master = tmp_path / 'maestro.dxf'
    drawing = ezdxf.new('R2018')
    drawing.modelspace().add_line((0, 0), (2, 2))
    drawing.saveas(master)
    target = tmp_path / 'vistas.dxf'
    sources = _sources_recipe({master: _stamp(master)}, target)
    doc = _views_doc(tmp_path, sources)

    again = ezdxf.readfile(master)
    again.header['$CECOLOR'] = 3
    for viewport in again.viewports:
        viewport.dxf.center = (5.0, 5.0)
        viewport.dxf.height = 3.5
    again.saveas(master)
    os.utime(master, ns=(0, 123456789))
    assert views_changed(target, doc) is False
    assert _content_fingerprint(master) == sources[0]['hash']


def test_old_recipe_without_hash_falls_back_to_stamps(tmp_path):
    master = tmp_path / 'maestro.dxf'
    ezdxf.new('R2018').saveas(master)
    target = tmp_path / 'vistas.dxf'
    stamp = _stamp(master)
    sources = [{'path': 'maestro.dxf', 'size': stamp[2],
                'mtime_ns': stamp[3]}]
    doc = _views_doc(tmp_path, sources)
    assert views_changed(target, doc) is False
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
