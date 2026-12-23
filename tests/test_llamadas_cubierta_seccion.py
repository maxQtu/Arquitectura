# SPDX-License-Identifier: GPL-3.0-or-later
"""Scalable roof construction callouts in automatic sections.

Flat-slab (palomero) roofs name tile+bardo+tabique+insulation;
inclined-slab roofs only name the tile with its pitch.  The callouts
are the linked Architecture text callouts, so changing the drawing
scale resizes text and frame together, also after a view regeneration
renumbers every DXF handle.
"""
from types import SimpleNamespace

import ezdxf
import pytest

from arquitectura import annotations
from arquitectura.automatic_elevations import Source
from arquitectura.planar_geometry import Cut
from arquitectura.roof_elevations import RoofSource
from arquitectura.roofs import _edges
from arquitectura.sections import (AddSection, build_section, preview,
                                  roof_section_callouts)
from arquitectura.selected_roof_geometry import geometry

POINTS = ((0., 0.), (10., 0.), (10., 8.), (0., 8.))


def _document(scale=50):
    doc = ezdxf.new('R2018')
    doc.units = 6  # metres
    doc.header['$DIMSCALE'] = scale
    return SimpleNamespace(doc=doc, path=None, dirty=False, revision=0)


def _section(document, inclined=0., side=1):
    roof = RoofSource(
        geometry(POINTS, (40.,) * 4), tuple(_edges(POINTS)), roof_type=5,
        support_known=True, openings=(), inclined_slab_m=inclined)
    floor = Source('B', 'Planta', 1., height_m=3., slab_m=.3)
    top = Source('CUB', 'Cubierta', 1., roof=roof, height_m=0., slab_m=.3)
    return build_section(document, (floor, top),
                         Cut((5., -1.), (5., 9.), side),
                         extras=(((), None), ((), None)))


def _crosses(first, second):
    """True when two leader segments cross in their interiors."""
    def orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - \
            (q[1] - p[1]) * (r[0] - p[0])
    a, b = first
    c, d = second
    return orient(a, b, c) * orient(a, b, d) < 0 and \
        orient(c, d, a) * orient(c, d, b) < 0


def _assert_other_side(section):
    callouts = section.roof_callouts
    # On the falling, right-hand slope (ridge at x=4 in this section):
    # targets step rightwards and downwards from the ridge.
    assert all(c.target[0] > 4. for c in callouts)
    targets = [c.target for c in callouts]
    assert [t[0] for t in targets] == sorted(t[0] for t in targets)
    # Frames clear the falling profile (40% from the ridge at z=4.9)
    # across their whole width: nothing invades the drawing.
    for c in callouts:
        left = min(max(c.anchor[0], 4.), 8.)
        profile = 4.9 - .4 * (left - 4.)
        assert c.anchor[1] > profile
    # Leaders fan out without crossing each other.
    leaders = [(c.target, c.anchor) for c in callouts]
    for i, first in enumerate(leaders):
        for second in leaders[i + 1:]:
            assert not _crosses(first, second)


def test_forjado_plano_cuatro_llamadas():
    section = _section(_document())
    assert [c.text for c in section.roof_callouts] == [
        'TEJA CERAMICA PTE=40%', 'BARDO CERAMICO',
        'TABIQUE PALOMERO', 'AISLAMIENTO TERMICO']
    # Construction order reads top to bottom (tile first, insulation
    # last), staggered rightwards and downwards, frames never overlap.
    anchors = [c.anchor for c in section.roof_callouts]
    assert [a[0] for a in anchors] == sorted(a[0] for a in anchors)
    assert [a[1] for a in anchors] == sorted(
        (a[1] for a in anchors), reverse=True)
    for first, second in zip(section.roof_callouts,
                             section.roof_callouts[1:]):
        assert first.anchor[1] >= second.anchor[1] + second.height
    _assert_other_side(section)
    # Insulation points at the flat slab top (z=3.3 in this section).
    assert section.roof_callouts[-1].target[1] == pytest.approx(3.315)
    # Preview carries leaders and frames.
    assert len(preview(section, (0., 0.))) > len(section.lines)


def test_forjado_inclinado_solo_teja_con_pendiente():
    section = _section(_document(), inclined=.3)
    assert [c.text for c in section.roof_callouts] == [
        'TEJA CERAMICA PTE=40%']


def test_corte_invertido_llamadas_en_vista():
    section = _section(_document(), side=-1)
    assert [c.text for c in section.roof_callouts] == [
        'TEJA CERAMICA PTE=40%', 'BARDO CERAMICO',
        'TABIQUE PALOMERO', 'AISLAMIENTO TERMICO']
    anchors = [c.anchor for c in section.roof_callouts]
    assert [a[1] for a in anchors] == sorted(
        (a[1] for a in anchors), reverse=True)
    # Mirrored on the sheet, the falling slope is still the right side.
    _assert_other_side(section)


def _add_section(document, section):
    from core.commands import Command
    if not hasattr(Command, 'space'):
        def space(self, doc):
            self._space = doc.doc.modelspace()
            return self._space
        Command.space = space
    command = AddSection(document, section, (0., 0.))
    command.do(document)
    return command


def test_llamadas_escalables_con_la_escala():
    document = _document(50)
    command = _add_section(document, _section(document))
    texts = [e for e in command.entities if e.dxftype() == 'MTEXT']
    assert [e.plain_text() for e in texts] == [
        'TEJA CERAMICA PTE=40%', 'BARDO CERAMICO',
        'TABIQUE PALOMERO', 'AISLAMIENTO TERMICO']
    assert all(e.has_xdata(annotations.APPID) for e in texts)
    frames = [e for e in command.entities if e.dxftype() == 'LWPOLYLINE']
    assert len(frames) == 4
    height = texts[0].dxf.char_height
    width = max(p[0] for p in frames[0].get_points('xy')) - \
        min(p[0] for p in frames[0].get_points('xy'))
    # 1:50 -> 1:100: text and frame double together.
    document.doc.header['$DIMSCALE'] = 100
    annotations.refresh_texts(document)
    assert texts[0].dxf.char_height == pytest.approx(height * 2)
    new_width = max(p[0] for p in frames[0].get_points('xy')) - \
        min(p[0] for p in frames[0].get_points('xy'))
    assert new_width == pytest.approx(width * 2, rel=.05)
    # Undo removes the whole section, callouts included; redo restores.
    command.undo(document)
    assert not list(document.doc.modelspace().query('MTEXT'))
    command.do(document)
    assert len(list(document.doc.modelspace().query('MTEXT'))) == 4


def test_llamadas_sobreviven_regeneracion_handles():
    # View regeneration imports generated entities into the old DXF,
    # renumbering handles; the callout frame must still refit on a
    # scale change afterwards.
    from ezdxf import xref
    document = _document(50)
    _add_section(document, _section(document))
    target = ezdxf.new('R2018')
    target.units = 6
    target.header['$DIMSCALE'] = 50
    loader = xref.Loader(document.doc, target,
                         conflict_policy=xref.ConflictPolicy.KEEP)
    loader.load_modelspace()
    loader.execute()
    imported = SimpleNamespace(doc=target, path=None, dirty=False,
                               revision=0)
    texts = list(target.modelspace().query('MTEXT'))
    assert len(texts) == 4
    frames = list(target.modelspace().query('LWPOLYLINE'))
    assert len(frames) == 4
    height = texts[0].dxf.char_height
    width = max(p[0] for p in frames[0].get_points('xy')) - \
        min(p[0] for p in frames[0].get_points('xy'))
    target.header['$DIMSCALE'] = 100
    annotations.refresh_texts(imported)
    assert texts[0].dxf.char_height == pytest.approx(height * 2)
    new_width = max(p[0] for p in frames[0].get_points('xy')) - \
        min(p[0] for p in frames[0].get_points('xy'))
    assert new_width == pytest.approx(width * 2, rel=.05)
    assert not target.audit().errors


def test_orden_arriba_abajo_sin_cruces_en_ambos_faldones():
    # Falling slope (preferred side) and a lone rising slope both read
    # TEJA, BARDO, TABIQUE, AISLAMIENTO from top to bottom, with no
    # leader crossing another.
    for segment in (((4., 4.9), (8., 3.3), 40.),
                    ((0., 3.3), (4., 4.9), 40.)):
        callouts = roof_section_callouts(
            (segment,), 3.3, inclined=False, text_height=.15)
        assert [c.text for c in callouts] == [
            'TEJA CERAMICA PTE=40%', 'BARDO CERAMICO',
            'TABIQUE PALOMERO', 'AISLAMIENTO TERMICO']
        heights = [c.anchor[1] for c in callouts]
        assert heights == sorted(heights, reverse=True)
        leaders = [(c.target, c.anchor) for c in callouts]
        for i, first in enumerate(leaders):
            for second in leaders[i + 1:]:
                assert not _crosses(first, second)
