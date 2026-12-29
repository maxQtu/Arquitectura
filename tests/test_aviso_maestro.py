import json
import os

import ezdxf

from arquitectura.automatic_views_2d import (
    MASTER_RECORD, VIEW_APPID, _sources_recipe, _stamp,
    master_views_changed)
from arquitectura.view_open_notice import master_pending


def _master_doc(sources=None, generated=True):
    doc = ezdxf.new('R2018')
    if VIEW_APPID not in doc.appids:
        doc.appids.new(VIEW_APPID)
    if generated:
        line = doc.modelspace().add_line((0, 0), (1, 1))
        line.set_xdata(VIEW_APPID, [(1000, 'Alzado Norte')])
    data = {'version': 2, 'origins': {'Alzado Norte': [0.0, 0.0]},
            'options': {'elevations': ['Norte'], 'sections': [],
                        'isometrics': [], 'graphic': True, 'levels': True},
            'counts': [['Alzado Norte', 1]]}
    if sources is not None:
        data['sources'] = sources
    raw = json.dumps(data)
    doc.rootdict.add_xrecord(MASTER_RECORD).reset(
        [(1, raw[i:i + 200]) for i in range(0, len(raw), 200)])
    return doc


def test_master_views_changed_by_plan_fingerprint(tmp_path):
    plan = tmp_path / 'B.dxf'
    drawing = ezdxf.new('R2018')
    drawing.modelspace().add_line((0, 0), (2, 2))
    drawing.saveas(plan)
    master = tmp_path / 'maestro.dxf'
    sources = _sources_recipe({plan: _stamp(plan)}, master)
    doc = _master_doc(sources)
    assert master_views_changed(master, doc) is False
    # Re-saving the plan without real changes does not warn.
    again = ezdxf.readfile(plan)
    again.saveas(plan)
    os.utime(plan, ns=(0, 123456789))
    assert master_views_changed(master, doc) is False
    # A real edit warns.
    edited = ezdxf.readfile(plan)
    edited.modelspace().add_line((0, 0), (1, 1))
    edited.saveas(plan)
    assert master_views_changed(master, doc) is True


def test_master_without_generated_views_is_silent(tmp_path):
    master = tmp_path / 'maestro.dxf'
    # No master record at all (foreign drawing).
    assert master_views_changed(master, ezdxf.new('R2018')) is None
    # Record from remembering DXF cuts, but nothing generated here.
    doc = _master_doc(sources=[], generated=False)
    assert master_views_changed(master, doc) is None
    # Generated views but no fingerprint baseline and no neighbour DXF.
    doc = _master_doc(sources=None)
    assert master_views_changed(master, doc) is None


def test_legacy_master_borrows_neighbour_views_baseline(tmp_path):
    from arquitectura.automatic_views_2d import RECORD
    plan = tmp_path / 'B.dxf'
    ezdxf.new('R2018').saveas(plan)
    master = tmp_path / 'maestro.dxf'
    ezdxf.new('R2018').saveas(master)
    views = tmp_path / '__VISTAS.dxf'
    sources = _sources_recipe(
        {master: _stamp(master), plan: _stamp(plan)}, views)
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
    doc.saveas(views)
    legacy = _master_doc(sources=None)
    assert master_views_changed(master, legacy) is False
    edited = ezdxf.readfile(plan)
    edited.modelspace().add_circle((0, 0), 1)
    edited.saveas(plan)
    assert master_views_changed(master, legacy) is True


class _Doc:
    def __init__(self, path, doc):
        self.path = path
        self.doc = doc
        self.dirty = False


def test_master_pending_nothing_generated(tmp_path):
    document = _Doc(tmp_path / 'ajeno.dxf', ezdxf.new('R2018'))
    assert master_pending(document) == (None, None)
    assert document.dirty is False
