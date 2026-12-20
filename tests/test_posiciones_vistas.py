# SPDX-License-Identifier: GPL-3.0-or-later
import ezdxf
from ezdxf.enums import TextEntityAlignment

from arquitectura.automatic_views_2d import VIEW_APPID, update_anchors


def _doc():
    doc = ezdxf.new('R2018')
    doc.appids.new(VIEW_APPID)
    return doc


def _view(doc, name, title, at, box=(0., 0., 4., 3.)):
    space = doc.modelspace()
    line = space.add_line((box[0], box[1]), (box[2], box[3]))
    line.set_xdata(VIEW_APPID, [(1000, name)])
    text = space.add_text(title, dxfattribs={'height': .3})
    text.set_placement(at, align=TextEntityAlignment.MIDDLE_CENTER)
    text.set_xdata(VIEW_APPID, [(1000, name)])
    return line, text


def test_moved_view_anchor_follows_title():
    doc = _doc()
    line, text = _view(doc, 'Alzado Norte', 'ALZADO NORTE', (2., -.5))
    line.translate(30., 12., 0.)
    text.translate(30., 12., 0.)
    meta = {'origins': {'Alzado Norte': [1., 2.]},
            'boxes': {'Alzado Norte': [0., 0., 4., 3.]},
            'titles': {'Alzado Norte': [2., -.5]}}
    anchors, legacy, plans = update_anchors(doc, meta)
    assert anchors['Alzado Norte'] == (31., 14.)
    assert legacy == {} and plans == {}


def test_unmoved_view_keeps_anchor():
    doc = _doc()
    _view(doc, 'Sección A-A', 'SECCIÓN A-A', (2., -.5))
    meta = {'origins': {'Sección A-A': [1., 2.]},
            'boxes': {'Sección A-A': [0., 0., 4., 3.]},
            'titles': {'Sección A-A': [2., -.5]}}
    anchors, legacy, _ = update_anchors(doc, meta)
    assert anchors['Sección A-A'] == (1., 2.)
    assert legacy == {}


def test_box_fallback_without_title():
    doc = _doc()
    line, text = _view(doc, 'Isométrica SE', 'ISOMÉTRICA SE', (2., -.5))
    doc.modelspace().delete_entity(text)
    line.translate(-7., 5., 0.)
    meta = {'origins': {'Isométrica SE': [1., 2.]},
            'boxes': {'Isométrica SE': [0., 0., 4., 3.]},
            'titles': {'Isométrica SE': [2., -.5]}}
    anchors, _, _ = update_anchors(doc, meta)
    assert anchors['Isométrica SE'] == (-6., 7.)


def test_legacy_recipe_reports_current_corner():
    doc = _doc()
    line, text = _view(doc, 'Alzado Sur', 'ALZADO SUR', (2., -.5))
    line.translate(10., -4., 0.)
    text.translate(10., -4., 0.)
    meta = {'origins': {'Alzado Sur': [1., 2.]}}
    anchors, legacy, _ = update_anchors(doc, meta)
    assert anchors['Alzado Sur'] == (1., 2.)
    # Corner of line+title: title dips below the line box.
    assert legacy['Alzado Sur'][0] <= 10.
    assert legacy['Alzado Sur'][1] < -4.


def test_section_plan_insert_preserved():
    doc = _doc()
    _view(doc, 'Sección A-A', 'SECCIÓN A-A', (2., -.5))
    doc.blocks.new('PLANTA')
    plan = doc.modelspace().add_blockref('PLANTA', (40., -20.))
    plan.set_xdata(VIEW_APPID, [(1000, 'Sección A-A')])
    doc.appids.new('INGECAD_ARCH_SECTION_PLAN')
    plan.set_xdata('INGECAD_ARCH_SECTION_PLAN', [(1000, 'AA')])
    meta = {'origins': {'Sección A-A': [0., 0.]},
            'titles': {'Sección A-A': [2., -.5]}}
    anchors, legacy, plans = update_anchors(doc, meta)
    assert plans == {'Sección A-A': (40., -20.)}
    assert anchors['Sección A-A'] == (0., 0.)
