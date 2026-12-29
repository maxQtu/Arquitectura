# SPDX-License-Identifier: GPL-3.0-or-later
"""Pasamanos de pared: eje separado de la pared, soportes y vistas."""
import math
from dataclasses import replace

import ezdxf

from arquitectura.railings import (
    Railing, aligned_centerline, handrail_plan_paths, handrail_supports,
    handrail_wall_points, project_railings, railing_data, AddRailing,
)


def handrail(points=((0, 0), (4, 0), (4, 3)), side=1, height=1.0,
             distance=.05, spacing=1.5):
    axis = aligned_centerline(points, 2 * distance, [side] * (len(points) - 1))
    return Railing(axis, "pasamanos", height, distance, spacing,
                   side=side).checked(1.0)


def test_axis_sits_5cm_from_wall_on_the_left_by_default():
    rail = handrail()
    # Drawn east then north along the wall: rail is left of travel.
    assert rail.points[0] == (0.0, .05)
    assert math.isclose(rail.points[1][0], 3.95)
    assert math.isclose(rail.points[1][1], .05)
    assert rail.points[2] == (3.95, 3.0)
    wall = handrail_wall_points(rail, 1.0)
    assert all(math.dist(a,b)<1e-9 for a,b in zip(wall,((0,0),(4,0),(4,3))))


def test_side_right_mirrors_across_the_wall():
    rail = handrail(side=-1)
    assert rail.points[0] == (0.0, -.05)
    assert math.dist(handrail_wall_points(rail, 1.0)[1], (4.0, 0.0)) < 1e-9


def test_supports_at_ends_bend_and_at_most_1_5m():
    rail = handrail()
    supports = handrail_supports(rail, 1.0)
    rail_pts = [p for p, _q in supports]
    assert math.isclose(math.dist(rail_pts[0], rail.points[0]), .03)
    assert math.isclose(math.dist(rail_pts[-1], rail.points[-1]), .03)
    # Bend: one anchor 5 cm before the corner on each leg, never on
    # the bend/bisector itself.
    assert rail.points[1] not in rail_pts
    near=[p for p in rail_pts if math.dist(p,rail.points[1])<.2]
    assert len(near)==2
    assert all(math.isclose(math.dist(p,rail.points[1]),.05,abs_tol=1e-9)
               for p in near)
    for a, b in zip(rail_pts, rail_pts[1:]):
        assert math.dist(a, b) <= 1.5 + 1e-9
    # Every bracket reaches back to the wall line (5 cm away).
    for p, q in supports:
        assert math.isclose(math.dist(p, q), .05, abs_tol=.01)


def test_height_distance_and_spacing_are_editable():
    rail = handrail(height=.90, distance=.08, spacing=1.0)
    assert rail.height_m == .90 and rail.width_m == .08
    supports = handrail_supports(rail, 1.0)
    assert all(math.dist(a, b) <= 1.0 + 1e-9
               for (a, _), (b, _) in zip(supports, supports[1:]))
    edited = replace(rail, height_m=1.10).checked(1.0)
    assert edited.height_m == 1.10


def test_plan_paths_tube_outline_plus_simple_bracket_ticks():
    rail = handrail()
    paths = handrail_plan_paths(rail, 1.0)
    supports = handrail_supports(rail, 1.0)
    assert len(paths) == 1 + len(supports)
    outline, closed = paths[0]
    assert closed
    ys = {round(y, 6) for _x, y in outline}
    assert .03 in ys and .07 in ys
    # Simple anchors: one open tick line each, tube face to wall.
    for tick, tick_closed in paths[1:]:
        assert not tick_closed and len(tick) == 2


def test_roundtrip_through_xdata_keeps_side():
    doc = ezdxf.new("R2018")
    doc.header["$INSUNITS"] = 6  # metres

    class FakeDoc:
        pass

    fake = FakeDoc()
    fake.doc = doc
    fake.dirty = False
    fake.modelspace = doc.modelspace
    # AddRailing only needs _check_modelspace + unit_factor on the doc.
    import arquitectura.railings as railings
    original_check = railings._check_modelspace
    railings._check_modelspace = lambda document: None
    try:
        command = AddRailing.__new__(AddRailing)
        # Build through the real constructor with a minimal document shim.
        class Doc:
            pass
        shim = Doc()
        shim.doc = doc
        shim.dirty = False
        # Command.space() from the host is stubbed in conftest; emulate it.
        AddRailing.space = lambda self, document: setattr(
            self, "_space", document.doc.modelspace())
        command = AddRailing(shim, handrail(side=-1))
        command.do(shim)
    finally:
        railings._check_modelspace = original_check
    entity = command.entity
    block = doc.blocks.get(entity.dxf.name)
    # Plan block holds the tube outline plus every bracket plate as
    # separate closed polylines, not one line.
    polylines = [e for e in block if e.dxftype() == "LWPOLYLINE"]
    assert len(polylines) == 1 + len(handrail_supports(handrail(side=-1), 1.0))
    assert polylines[0].closed
    assert not any(e.closed for e in polylines[1:])  # simple ticks
    read = railing_data(entity, block, 1.0)
    assert read.kind == "pasamanos"
    assert read.side == -1
    assert read.height_m == 1.0 and read.width_m == .05
    assert read.spacing_m == 1.5


def test_elevation_projection_shows_tube_and_brackets():
    doc = ezdxf.new("R2018")
    doc.header["$INSUNITS"] = 6

    class Doc:
        pass

    shim = Doc()
    shim.doc = doc
    rail = handrail(points=((0, 0), (4, 0)))
    placement = project_railings(shim, (rail,), 1.0, (1.0, 0.0), (0.0, 1.0))
    assert placement is not None
    ys = sorted({round(y, 6) for seg in placement.symbol.strokes for _x, y in seg})
    assert 1.0 in ys          # top of the tube at the handrail height
    assert .96 in ys         # underside of the 4 cm tube
    assert min(ys) >= .80    # nothing reaches the floor: no posts/balusters


def test_catalog_preview_has_no_hatched_wall_band():
    # The card follows the other previews: plan strip (wall, plates,
    # tube) over the elevation, with no diagonal hatch band.
    from pathlib import Path
    source = (Path(__file__).parent.parent / "arquitectura"
              / "railing_catalog.py").read_text(encoding="utf-8")
    branch = source.split("command=='ARCHHANDRAIL'")[1].split("elif")[0]
    assert "range(14,182,8)" not in branch          # no hatch strokes
    assert "QRectF(8,4,174,7)" in branch            # wall in plan
    assert "QRectF(8,18,174,5)" in branch           # tube in plan
    assert "QRectF(8,48,174,7)" in branch           # tube in elevation
    assert "QRectF(x-3,55,6,27)" not in branch       # no plate
    assert "QPointF(x,55),QPointF(x,82)" in branch   # simple tick


def test_components_are_round_tube_and_bracket_not_square_prisms():
    from arquitectura.section_visibility import railing_components
    rail = handrail(points=((0, 0), (4, 0)))
    comps = list(railing_components((rail,), 1.0))
    kinds = [kind for *_x, kind, _tops in comps]
    assert kinds.count('tube') == 1
    assert kinds.count('bracket') == len(handrail_supports(rail, 1.0))
    assert 'frame' not in kinds  # no square prism tube/bracket slabs
    for _r, poly, low, high, kind, _tops in comps:
        if kind == 'tube':
            assert (low, high) == (.96, 1.0)
        if kind == 'bracket':
            # Quad runs wall point -> rail point: it reaches the wall
            # line (y=0) and the rail axis (y=.05), never past the wall.
            ys = [y for _x, y in poly]
            assert min(ys) >= -.031 and max(ys) <= .081


def test_section_cut_across_tube_is_a_circle():
    from types import SimpleNamespace
    from arquitectura.planar_geometry import Cut
    from arquitectura.section_visibility import rail_geometry
    rail = handrail(points=((0, 0), (4, 0)))
    # Cut perpendicular to the tube, crossing its axis at x=2.
    detail, _back, _cuts = rail_geometry(
        SimpleNamespace(railings=(rail,)), Cut((2, -1), (2, 2)), 1., 0.)
    assert len(detail) >= 12  # circle approximated by segments
    xs = [x for seg in detail for x, _z in seg]
    zs = [z for seg in detail for _x, z in seg]
    # Circle of 4 cm diameter centred on the cut, top at 1.00 m.
    assert math.isclose(max(zs), 1.0, abs_tol=1e-6)
    assert math.isclose(min(zs), .96, abs_tol=1e-6)
    assert max(xs) - min(xs) <= .041


def test_section_background_tube_round_ends_and_bracket_arm():
    from types import SimpleNamespace
    from arquitectura.planar_geometry import Cut
    from arquitectura.section_visibility import rail_geometry
    rail = handrail(points=((0, 0), (4, 0)))
    # Longitudinal section looking at the wall: tube in background.
    _detail, back, _cuts = rail_geometry(
        SimpleNamespace(railings=(rail,)), Cut((-1, -.2), (5, -.2)), 1., 0.)
    lines = [line for _kind, group, _faces in back for line in group]
    assert lines
    zs = [z for seg in lines for _x, z in seg]
    assert math.isclose(max(zs), 1.0, abs_tol=1e-6)
    assert min(zs) >= .84 - 1e-6  # plate bottom, nothing hanging lower
    # No square end: no vertical stroke spanning the full tube depth
    # at the tube ends (x=1 and x=5 in cut coordinates).
    for (x0, z0), (x1, z1) in lines:
        if x0 == x1 and .96 <= min(z0, z1) and abs(z1 - z0) >= .039:
            assert x0 not in (1.0, 5.0)


def test_igz_tube_is_cylinder_and_nothing_crosses_wall():
    from arquitectura.igz_building import railing_parts
    rail = handrail(points=((0, 0), (4, 0)))
    parts = railing_parts(rail, 1.0, 0.0, 'P1')
    verts = [v for part in parts for face in part.faces for v in face]
    # Tube axis at y=.05, radius .02: round section reaches y .03-.07
    # and z .96-1.00, with intermediate ring vertices (not 4 corners).
    tube_verts = [v for v in verts if v[2] >= .955 and v[1] >= .02]
    ys = {round(v[1], 4) for v in tube_verts}
    assert len(ys) > 4
    assert math.isclose(min(ys), .03, abs_tol=1e-4)
    assert math.isclose(max(ys), .07, abs_tol=1e-4)
    # Nothing crosses the wall line y=0.
    assert min(v[1] for v in verts) >= -1e-9
    # Bracket plates reach the wall.
    assert any(abs(v[1]) < 1e-9 and .84 <= v[2] <= .96 for v in verts)


def test_elevation_round_ends_no_square_corners():
    doc = ezdxf.new("R2018"); doc.header["$INSUNITS"] = 6
    class Doc: pass
    shim = Doc(); shim.doc = doc
    rail = handrail(points=((0, 0), (4, 0)))
    placement = project_railings(shim, (rail,), 1.0, (1.0, 0.0), (0.0, -1.0))
    strokes = placement.symbol.strokes
    # Semicircular caps bulge past the axis ends (x=0 and x=4).
    xs = [x for seg in strokes for x, _y in seg]
    assert min(xs) <= .001 and max(xs) >= 4.039  # caps bulge 2 cm past axis ends (placement shifted +.02)
    # No vertical stroke spanning the whole tube depth at the ends
    # (the bracket plate sides below the tube are not end caps).
    for (x0, y0), (x1, y1) in strokes:
        if x0 == x1 and min(y0, y1) >= .96 - 1e-9 and abs(y1 - y0) >= .039:
            assert x0 not in (0.0, 4.0)


def test_plan_tick_stops_at_tube_face():
    rail = handrail(points=((0, 0), (4, 0)))
    paths = handrail_plan_paths(rail, 1.0)
    for tick, _closed in paths[1:]:
        ys = [y for _x, y in tick]
        assert min(ys) >= -1e-9 and max(ys) <= .03 + 1e-9


def test_elevation_simple_anchor_no_plate_no_centre_line():
    doc = ezdxf.new("R2018"); doc.header["$INSUNITS"] = 6
    class Doc: pass
    shim = Doc(); shim.doc = doc
    rail = handrail(points=((0, 0), (4, 0)))
    placement = project_railings(shim, (rail,), 1.0, (1.0, 0.0), (0.0, -1.0))
    strokes = placement.symbol.strokes
    # No centre line along the tube (z=.98) and no plate bottom (.84
    # horizontal): anchors are single vertical ticks .96 -> .84.
    assert not [s for s in strokes if abs(s[0][1]-.98)<1e-9 and abs(s[1][1]-.98)<1e-9 and abs(s[1][0]-s[0][0])>.5]
    assert not [s for s in strokes if abs(s[0][1]-.84)<1e-9 and abs(s[1][1]-.84)<1e-9 and s[0][0]!=s[1][0]]
    ticks=[s for s in strokes if s[0][0]==s[1][0]
           and {round(s[0][1],6),round(s[1][1],6)}=={.84,.96}]
    assert len(ticks)==len(handrail_supports(rail,1.0))


def test_elevation_bracket_hidden_behind_facade_wall():
    from arquitectura.automatic_elevations import Edge
    doc = ezdxf.new("R2018"); doc.header["$INSUNITS"] = 6
    class Doc: pass
    shim = Doc(); shim.doc = doc
    # Rail on the far side of the wall face at y=0, viewer from -y:
    # projected depth of the axis is +.05, the wall face depth is 0
    # in (u, d) = (+x, -y) coordinates, so the wall is in front.
    rail = handrail(points=((0, 0), (4, 0)), side=1)
    spans = [(0., 4., Edge(0., 4., 0., 0., 'w', True))]
    placement = project_railings(shim, (rail,), 1.0, (1.0, 0.0), (0.0, -1.0),
                                 wall_spans=spans)
    strokes = placement.symbol.strokes if placement else ()
    assert not [s for s in strokes if min(s[0][1], s[1][1]) < .96 - 1e-9]


def test_section_brackets_survive_wall_clipping():
    # Alfonso's B-B section: longitudinal tube in front of its wall,
    # only the diagonal bend bracket survived the downstream clip
    # against the projected wall face; the frontal ones collapsed
    # to zero-length points at the tube underside.
    from types import SimpleNamespace
    from arquitectura.automatic_elevations import Edge
    from arquitectura.planar_geometry import Cut
    from arquitectura.section_visibility import rail_geometry, visible_surface_line
    from arquitectura.stair_railings import wall_faces
    rail = handrail(points=((0, 0), (4, 0)), side=-1)  # axis y=-.05
    _detail, back, _cuts = rail_geometry(
        SimpleNamespace(railings=(rail,)), Cut((-1, -.2), (5, -.2)), 1., 0.)
    # Wall face behind the tube: cut x 1..5, depth -.2, full height.
    wall = tuple(wall_faces([(1., 5., Edge(1., 5., -.2, -.2, 'w', False))],
                            0., 2.6))
    clipped = []
    for _kind, lines, faces in back:
        clipped.extend(part for line in lines
                       for part in visible_surface_line(
                           line, faces, tuple(faces) + wall))
    assert clipped
    assert all(math.dist(a, b) > 1e-6 for a, b in clipped)
    # Every support keeps its simple vertical tick .96 -> .84.
    ticks=[(a,b) for a,b in clipped if a[0]==b[0]
           and {round(a[1],6),round(b[1],6)}=={.84,.96}]
    assert len(ticks) == len(handrail_supports(rail, 1.0))
    # Tube silhouette survives whole, caps included.
    tops = [(min(a[0], b[0]), max(a[0], b[0])) for a, b in clipped
            if abs(a[1] - 1.0) < 1e-9 and abs(b[1] - 1.0) < 1e-9]
    assert any(l <= 1.0 + 1e-9 and r >= 5.0 - 1e-9 for l, r in tops)


def test_section_overlapping_tube_silhouettes_drawn_once():
    # Handrails on both faces of one wall (Alfonso's B.dxf) project
    # onto the same tube lines in a longitudinal section.
    from types import SimpleNamespace
    from arquitectura.planar_geometry import Cut
    from arquitectura.section_visibility import rail_geometry
    rails = (handrail(points=((0, 0), (4, 0)), side=-1),
             handrail(points=((0, 0), (4, 0)), side=1))
    _detail, back, _cuts = rail_geometry(
        SimpleNamespace(railings=rails), Cut((-1, -.2), (5, -.2)), 1., 0.)
    lines = [line for _kind, group, _faces in back for line in group]
    for z in (1.0, .96):
        spans = [(min(a[0], b[0]), max(a[0], b[0])) for a, b in lines
                 if abs(a[1] - z) < 1e-9 and abs(b[1] - z) < 1e-9
                 and math.dist(a, b) > .5]
        assert len(spans) == 1, (z, spans)
    assert all(math.dist(a, b) > 1e-9 for a, b in lines)


def test_slope_beside_straight_ramp_and_stair():
    from types import SimpleNamespace
    from arquitectura.railings import handrail_with_slope, handrail_profile
    rail = handrail(points=((0, .35), (4, .35)))
    ramp = SimpleNamespace(corners=((0, -.5), (4, -.5), (4, .5), (0, .5)),
                           rise_m=1.0)
    sloped = handrail_with_slope(rail, (ramp,), (), 1.0)
    assert handrail_profile(sloped) == (0., 1.)
    # Far from any ramp/stair: unchanged, horizontal.
    far = handrail(points=((0, 5), (4, 5)))
    assert handrail_with_slope(far, (ramp,), (), 1.0).profile_m == ()
    # Straight stair flight.
    stair = SimpleNamespace(
        flights=(((0, 0), (3, 0), 10, 0),), rise_m=1.7, width=1.,
        width_for=lambda i: 1., point=lambda p: p)
    import arquitectura.intelligent_stairs as stairs_mod
    orig = stairs_mod.riser_count
    stairs_mod.riser_count = lambda s: 10
    try:
        rail2 = handrail(points=((0, .55), (3, .55)))
        sloped2 = handrail_with_slope(rail2, (), (stair,), 1.0)
    finally:
        stairs_mod.riser_count = orig
    assert handrail_profile(sloped2) == (0., 1.7)


def test_carpentry_symbol_has_anchor_ticks_no_centre_line():
    from types import SimpleNamespace
    from arquitectura.carpentry_schedule import symbol
    item = SimpleNamespace(family='PM', height_m=1.0)
    strokes = symbol(item, None, 1.0, 1.0, 1.0)
    ticks = [s for s in strokes if s[0][0] == s[1][0] and s[0][1] != s[1][1]]
    assert len(ticks) >= 5


def test_section_no_circles_or_arcs_from_handrail_behind_wall():
    # Alfonso's dev.115 section: L-shaped handrails on both faces of
    # one wall; the far one's cap arcs and bend circle showed through
    # the wall because every component shared one pool of supporting
    # faces. Only the near tube (one free-end cap) may appear.
    from types import SimpleNamespace
    from arquitectura.automatic_elevations import Edge
    from arquitectura.planar_geometry import Cut
    from arquitectura.section_visibility import rail_geometry
    rails = (handrail(side=-1), handrail(side=1))
    # Wall face between the two axes: cut x 1..5 at depth -.2.
    spans = [(1., 5., Edge(1., 5., -.2, -.2, 'w', False))]
    _detail, back, _cuts = rail_geometry(
        SimpleNamespace(railings=rails), Cut((-1, -.2), (5, -.2)), 1., 0.,
        spans=spans)
    lines = [line for _kind, group, _faces in back for line in group]
    assert lines
    # Short diagonal strokes in the tube band are cap/circle segments:
    # exactly the near free end's 8-segment semicircle, nothing from
    # the far handrail and no bend circle inside the profile.
    arcs = [(a, b) for a, b in lines
            if .96 <= min(a[1], b[1]) and max(a[1], b[1]) <= 1.0
            and abs(a[0] - b[0]) > 1e-9 and abs(a[1] - b[1]) > 1e-9
            and math.dist(a, b) < .03]
    assert len(arcs) == 8, arcs
    assert all(x <= 1.0 for seg in arcs for x, _z in seg)
    # The near tube silhouette is there once, whole.
    tops = [(min(a[0], b[0]), max(a[0], b[0])) for a, b in lines
            if abs(a[1] - 1.0) < 1e-9 and abs(b[1] - 1.0) < 1e-9
            and math.dist(a, b) > .5]
    assert len(tops) == 1 and tops[0][0] <= 1.0 and tops[0][1] >= 5.0


def _spatial_lines(projector, rails, capsule_ends=False):
    from arquitectura.isometric import _Drawing, draw_railing_components
    from arquitectura.section_visibility import railing_components
    drawing = _Drawing(projector)
    draw_railing_components(drawing, railing_components(rails, 1.0), 0.,
                            capsule_ends=capsule_ends)
    return list(drawing.visible())


def test_isometric_tube_has_double_silhouette_off_the_wall():
    # Dev.115 isometric: top/underside strokes lay inside the tube's
    # own facet masks, so one was hidden and the tube read as a single
    # line on the wall edge. Both silhouette generators must survive
    # hidden-line removal, ~4 cm apart on screen.
    from arquitectura.isometric import projector
    rail = handrail(points=((0, 0), (4, 0)), side=-1)
    lines = _spatial_lines(projector('SE'), (rail,))
    long = [(a, b) for a, b in lines if math.dist(a, b) > 3.]
    assert len(long) == 2, long
    (a, b), (c, d) = long
    # Parallel, separated by the projected tube diameter.
    assert math.isclose(math.dist(a, c), math.dist(b, d), abs_tol=1e-6)
    assert .025 < math.dist(a, c) < .05
    # No centre line between them.
    assert not any(math.dist(p, q) > 3. for p, q in lines
                   if (p, q) not in long)


def test_elevation_capsule_ends_and_end_on_circle():
    # Project elevations drew the flat cap ring edge-on: a vertical
    # stroke, square ends. Free ends are semicircles bulging 2 cm past
    # the axis end; end-on the tube is a 4 cm circle.
    from arquitectura.automatic_elevations import basis
    def elevation(orientation):
        u, d = basis(orientation)
        return lambda p: (p[0]*u[0]+p[1]*u[1], p[0]*d[0]+p[1]*d[1], p[2])
    rail = handrail(points=((0, 0), (4, 0)), side=-1)
    lines = _spatial_lines(elevation('Sur'), (rail,), capsule_ends=True)
    xs = [x for seg in lines for x, _y in seg]
    assert min(xs) < -.015 and max(xs) > 4.015  # caps bulge past ends
    for (x0, y0), (x1, y1) in lines:
        if x0 == x1 and abs(y1 - y0) >= .039:
            assert x0 not in (0.0, 4.0)  # no square cap stroke
    end_on = _spatial_lines(elevation('Este'), (rail,), capsule_ends=True)
    band = [(a, b) for a, b in end_on
            if .95 < min(a[1], b[1]) and max(a[1], b[1]) < 1.01]
    assert len(band) >= 12  # circle segments
    ys = [y for seg in band for _x, y in seg]
    assert math.isclose(max(ys) - min(ys), .041, abs_tol=.002)


def test_legacy_elevation_no_caps_at_bends_or_behind_wall():
    # project_railings capped every vertex (each appears once in
    # points), forming circles at bends, and drew end-on rings through
    # the wall. Only the two free ends get caps.
    doc = ezdxf.new("R2018")
    doc.header["$INSUNITS"] = 6

    class Doc:
        pass

    shim = Doc()
    shim.doc = doc
    rail = handrail()  # L shape, axis y=.05 then x=3.95
    placement = project_railings(shim, (rail,), 1.0, (1.0, 0.0), (0.0, -1.0))
    strokes = placement.symbol.strokes
    arcs = [(a, b) for a, b in strokes
            if .96 <= min(a[1], b[1]) and max(a[1], b[1]) <= 1.0
            and abs(a[0] - b[0]) > 1e-9 and abs(a[1] - b[1]) > 1e-9
            and math.dist(a, b) < .03]
    # One free-end semicircle (8 segments) at x=0; the bend at x=3.95
    # and the end-on leg contribute no circle.
    assert len(arcs) == 8, arcs
    assert all(x < .1 for seg in arcs for x, _y in seg)
