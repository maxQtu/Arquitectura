# SPDX-License-Identifier: GPL-3.0-or-later
"""Chamfered flat-slab edge: the cut solid must follow the chamfer.

Regression: the automatic section drew the chamfer diagonal but the
slab mass stayed the rectangle of the lower (inset) outline, so the
triangle under the eave was left empty and a vertical cut line showed
inside the slab.
"""
from dataclasses import replace
from types import SimpleNamespace

import ezdxf
import pytest

from arquitectura.automatic_elevations import Source
from arquitectura.planar_geometry import Cut
from arquitectura.roof_elevations import RoofSource
from arquitectura.roofs import _edges
from arquitectura.sections import build_section
from arquitectura.selected_roof_geometry import geometry
from arquitectura.slabs import Slab, projection_layers

POINTS = ((0., 0.), (10., 0.), (10., 8.), (0., 8.))


def _section():
    roof = RoofSource(
        geometry(POINTS, (30.,) * 4), tuple(_edges(POINTS)), roof_type=5,
        support_known=True, openings=(), inclined_slab_m=0.,
        edge_profiles=((7, .15),) * 4)
    floor = Source('B', 'Planta', 1., height_m=3., slab_m=.3)
    top = Source('CUB', 'Cubierta', 1., roof=roof, height_m=0., slab_m=.3)
    doc = ezdxf.new('R2018')
    doc.units = 6
    document = SimpleNamespace(doc=doc, path=None)
    # Cut across the short sides: stations run along Y from -1 to 9.
    return build_section(document, (floor, top), Cut((5., -1.), (5., 9.)),
                         extras=(((), None), ((), None)), mass_color=True)


def test_section_mass_follows_chamfer():
    section = _section()
    # Slab band z 3.0..3.3; mass polygons are shifted so min station = 0.
    polys = [p for p in section.mass_polygons
             if max(y for _, y in p) <= 3.3 + 1e-6
             and min(y for _, y in p) >= 3.0 - 1e-6]
    assert polys
    # The chamfer triangle is filled: some polygon reaches the eave
    # station at the top of the band and the inset station at the bottom.
    def has_vertex(poly, x, y):
        return any(abs(px - x) < 1e-6 and abs(py - y) < 1e-6
                   for px, py in poly)
    xs_top = [x for p in polys for x, y in p if abs(y - 3.3) < 1e-6]
    xs_bottom = [x for p in polys for x, y in p if abs(y - 3.0) < 1e-6]
    assert min(xs_top) < min(xs_bottom) - .1
    assert max(xs_top) > max(xs_bottom) + .1
    assert any(has_vertex(p, min(xs_top), 3.3) and
               has_vertex(p, min(xs_bottom), 3.0) for p in polys)


def test_section_has_no_vertical_line_inside_chamfer():
    section = _section()
    verticals = [(a, b) for a, b, layer in section.lines
                 if abs(a[0] - b[0]) < 1e-9
                 and min(a[1], b[1]) >= 3.0 - 1e-6
                 and max(a[1], b[1]) <= 3.3 + 1e-6
                 and abs(a[1] - b[1]) > .1]
    # Only the two chamfer diagonals close the band; no vertical cut
    # line at the inset outline inside the slab.
    assert verticals == []


def test_slab_draw_uses_sloped_face():
    from arquitectura.slab_grades import draw
    slab = Slab(POINTS, thickness_m=.3,
                edge_profiles=((7, .15),) * 4).checked()
    surfaces = []

    class Drawing:
        def line(self, a, b, *, joint=False):
            pass

        def surface(self, ring, holes=(), **kwargs):
            surfaces.append(ring)

    draw(Drawing(), slab, 1., 3.)
    # A sloped side face joins the eave outline (z=3) to the inset
    # lower outline (z=2.7); a straight prism would not.
    assert any(any(p == (0., 0., 3.) for p in ring)
               and any(p == pytest.approx((.15, .15, 2.7)) for p in ring)
               for ring in surfaces)


def test_projection_layers_keep_both_outlines():
    slab = Slab(POINTS, thickness_m=.3,
                edge_profiles=((7, .15),) * 4).checked()
    (top, bottom, lo, hi), = projection_layers(slab, 1.)
    assert top == POINTS
    assert bottom[0] == pytest.approx((.15, .15))
    assert (lo, hi) == (.3, 0.)


def test_projection_band_follows_chamfer():
    # Background (not cut) chamfered slab: the projected silhouette is
    # the trapezoid between the upper outline and the inset lower one,
    # not a rectangle standing on the lower outline.
    from arquitectura.section_slabs import projection
    bottom = ((.15, .15), (9.85, .15), (9.85, 7.85), (.15, 7.85))
    lines, faces, _ = projection(
        Cut((-1., 4.), (11., 4.)), [(bottom, 3., 3.3, POINTS)], (), 1.,
        with_bands=True)
    rounded = {tuple(sorted((tuple(round(v, 6) for v in a),
                              tuple(round(v, 6) for v in b))))
               for a, b in lines}
    assert ((1., 3.3), (11., 3.3)) in rounded
    assert ((1.15, 3.), (10.85, 3.)) in rounded
    assert ((1., 3.3), (1.15, 3.)) in rounded
    assert ((10.85, 3.), (11., 3.3)) in rounded
    assert not any(abs(a[0] - b[0]) < 1e-9 and abs(a[1] - b[1]) > .1
                   for a, b in lines)
    assert faces


def test_section_background_roof_slab_follows_chamfer():
    # L-shaped roof: the part behind the cut is wider than the cut part,
    # so its projected slab band shows beyond the cut trapezoid. Its far
    # end must close with the chamfer diagonal, top wider than bottom.
    points = ((0., 0.), (6., 0.), (6., 4.), (10., 4.), (10., 8.), (0., 8.))
    roof = RoofSource(
        geometry(points, (30.,) * 6), tuple(_edges(points)), roof_type=5,
        support_known=True, openings=(), inclined_slab_m=0.,
        edge_profiles=((7, .15),) * 6)
    floor = Source('B', 'Planta', 1., height_m=3., slab_m=.3)
    top = Source('CUB', 'Cubierta', 1., roof=roof, height_m=0., slab_m=.3)
    doc = ezdxf.new('R2018')
    doc.units = 6
    section = build_section(
        SimpleNamespace(doc=doc, path=None), (floor, top),
        Cut((-1., 2.), (11., 2.)), extras=(((), None), ((), None)))
    back = [(a, b) for a, b, layer in section.lines
            if layer == 'ARQ-SECCIONES-FONDO'
            and 3.0 - 1e-6 <= min(a[1], b[1])
            and max(a[1], b[1]) <= 3.3 + 1e-6]
    assert any(abs(a[1] - 3.3) < 1e-6 and abs(b[1] - 3.0) < 1e-6
               and a[0] > b[0] + .1 for a, b in back)
    assert not any(abs(a[0] - b[0]) < 1e-9 and abs(a[1] - b[1]) > .1
                   for a, b in back)


def test_projected_tile_trim_closes_at_eave_corner():
    # Background roof wider than the cut: the projected tile fascia
    # (10 cm) was open at the eave corner; it must close vertically.
    points = ((0., 0.), (6., 0.), (6., 4.), (10., 4.), (10., 8.), (0., 8.))
    roof = RoofSource(
        geometry(points, (30.,) * 6), tuple(_edges(points)), roof_type=5,
        support_known=True, openings=(), inclined_slab_m=0.,
        edge_profiles=((7, .15),) * 6, tile_hatch=True)
    floor = Source('B', 'Planta', 1., height_m=3., slab_m=.3)
    top = Source('CUB', 'Cubierta', 1., roof=roof, height_m=0., slab_m=.3)
    doc = ezdxf.new('R2018'); doc.units = 6
    section = build_section(
        SimpleNamespace(doc=doc, path=None), (floor, top),
        Cut((-1., 2.), (11., 2.)), extras=(((), None), ((), None)))
    caps = [(a, b) for a, b, layer in section.lines
            if layer == 'ARQ-SECCIONES-FONDO'
            and abs(a[0] - b[0]) < 1e-9
            and abs(abs(a[1] - b[1]) - .1) < 1e-6
            and min(a[1], b[1]) > 3.2]
    assert caps
    assert max(a[0] for a, _b in caps) > 9.5
