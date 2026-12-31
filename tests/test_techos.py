# SPDX-License-Identifier: GPL-3.0-or-later
"""Falsos techos: creación, capas, estancia ligada y cuadro.

En secciones, alzados y perspectivas no se dibujan (decisión de
Alfonso, dev.128): se dibujan en planta, en el plano emplazado que
prefiera, y a mano en sección.
"""
import math
from dataclasses import replace

import ezdxf

import arquitectura.ceilings as ceilings
from arquitectura.ceilings import (
    Ceiling, AddCeiling, EditCeiling, read_ceilings, room_at_point,
    sync_plan, apply_sync, FILL_LAYERS, LAYER)
from arquitectura.ceiling_table import collect, table_lines


def shim(doc):
    class Doc:
        pass
    fake = Doc()
    fake.doc = doc
    fake.dirty = False
    fake.active_layout = None
    fake.edit_block = None
    return fake


def new_doc():
    doc = ezdxf.new('R2018')
    doc.header['$INSUNITS'] = 6  # metres
    AddCeiling.space = lambda self, document: setattr(
        self, '_space', document.doc.modelspace())
    return doc


def add(document, ceiling):
    command = AddCeiling(document, ceiling)
    command.do(document)
    return command


def test_create_by_rectangle_fill_layer_starts_on():
    doc = new_doc()
    document = shim(doc)
    command = add(document, Ceiling(((0, 0), (4, 0), (4, 3), (0, 3)), 'fijo'))
    # El sombreado se enciende al crear el techo (dev.128).
    assert not doc.layers.get(FILL_LAYERS['fijo']).is_off()
    assert not doc.layers.get(LAYER).is_off()
    block = doc.blocks.get(command.entity.dxf.name)
    kinds = [(e.dxftype(), e.dxf.layer) for e in block]
    assert ('HATCH', FILL_LAYERS['fijo']) in kinds
    assert ('LWPOLYLINE', LAYER) in kinds
    contour = next(e for e in block if e.dxftype() == 'LWPOLYLINE')
    assert contour.dxf.color == 9
    assert contour.closed
    found = read_ceilings(doc.modelspace())
    assert len(found) == 1
    assert found[0][1].kind == 'fijo'
    assert found[0][1].height_m is None
    assert math.isclose(found[0][1].area_m2(1.0), 12.0)
    # Si Alfonso apaga la capa y crea otro techo de ese tipo, se
    # vuelve a encender para ver el sombreado nuevo.
    doc.layers.get(FILL_LAYERS['fijo']).off()
    add(document, Ceiling(((5, 0), (7, 0), (7, 2), (5, 2)), 'fijo'))
    assert not doc.layers.get(FILL_LAYERS['fijo']).is_off()
    command.undo(document)
    # Queda solo el segundo techo creado.
    assert len(read_ceilings(doc.modelspace())) == 1


def test_defaults_and_clear_height():
    assert Ceiling(((0, 0), (1, 0), (1, 1)), 'desmontable', 2.30).clear_height_m(2.7) == 2.30
    assert Ceiling(((0, 0), (1, 0), (1, 1)), 'exterior', 2.30).clear_height_m(3.2) == 2.30
    fijo = Ceiling(((0, 0), (1, 0), (1, 1)), 'fijo', None)
    assert math.isclose(fijo.clear_height_m(2.7), 2.65)
    assert math.isclose(fijo.clear_height_m(3.2), 3.15)


def test_edit_kind_and_height():
    doc = new_doc()
    document = shim(doc)
    command = add(document, Ceiling(((0, 0), (4, 0), (4, 3), (0, 3)), 'fijo'))
    _entity, ceiling = read_ceilings(doc.modelspace())[0]
    edit = EditCeiling(document, command.entity,
                       replace(ceiling, kind='desmontable', height_m=2.30))
    edit.do(document)
    found = read_ceilings(doc.modelspace())
    assert found[0][1].kind == 'desmontable'
    assert found[0][1].height_m == 2.30
    block = doc.blocks.get(command.entity.dxf.name)
    assert any(e.dxftype() == 'HATCH'
               and e.dxf.layer == FILL_LAYERS['desmontable'] for e in block)
    edit.undo(document)
    assert read_ceilings(doc.modelspace())[0][1].kind == 'fijo'


def _room(document, points, label='Baño'):
    from arquitectura import actions
    def _space(self, doc):
        self._space = doc.doc.modelspace()
        return self._space
    actions.AddRoomCommand.space = _space
    command = actions.AddRoomCommand(document, points, label=label)
    command.do(document)
    return command


def test_room_linked_ceiling_follows_room():
    doc = new_doc()
    document = shim(doc)
    room = _room(document, ((0, 0), (3, 0), (3, 2), (0, 2)))
    found = room_at_point(document, (1.5, 1.0))
    assert found is not None
    entity, geometry, data = found
    add(document, Ceiling(tuple(geometry.points), 'desmontable', 2.30,
                          tuple(geometry.bulges),
                          room_handle=str(entity.dxf.handle),
                          room_id=str(data.get('room_id') or '') or None))
    assert math.isclose(read_ceilings(doc.modelspace())[0][1].area_m2(1.0), 6.0)
    # The room grows: move its contour vertices out by 1 m in x.
    contour = entity
    contour.set_points([(0, 0), (4, 0), (4, 2), (0, 2)], format='xy')
    plan = sync_plan(document)
    assert len(plan.changes) == 1
    apply_sync(document, plan)
    assert math.isclose(read_ceilings(doc.modelspace())[0][1].area_m2(1.0), 8.0)


def test_table_one_floor_simple_and_two_floors_totals():
    doc = new_doc()
    document = shim(doc)
    add(document, Ceiling(((0, 0), (10, 0), (10, 7), (0, 7)), 'fijo', None,
                          level_name='Nivel 0'))
    add(document, Ceiling(((0, 8), (2, 8), (2, 10), (0, 10)),
                          'desmontable', 2.30, level_name='Nivel 0'))
    lines = table_lines(collect(document))
    text = '\n'.join(lines)
    assert 'FALSO TECHO FIJO = 70.00 m²' in text
    assert 'FALSO TECHO DESMONTABLE = 4.00 m²' in text
    assert 'TOTAL FALSOS TECHOS = 74.00 m²' in text
    assert 'SUBTOTAL' not in text
    add(document, Ceiling(((20, 0), (25, 0), (25, 4), (20, 4)), 'fijo', None,
                          level_name='Nivel 1'))
    add(document, Ceiling(((20, 5), (24, 5), (24, 8), (20, 8)),
                          'exterior', 2.30, level_name='Nivel 1'))
    text = '\n'.join(table_lines(collect(document)))
    assert 'SUBTOTAL NIVEL 0 = 74.00 m²' in text
    assert 'SUBTOTAL NIVEL 1 = 32.00 m²' in text
    assert 'TOTAL FALSO TECHO FIJO = 90.00 m²' in text
    assert 'TOTAL FALSO TECHO DE EXTERIOR = 12.00 m²' in text
    assert 'TOTAL FALSOS TECHOS = 106.00 m²' in text


def test_section_does_not_draw_false_ceiling():
    """Dev.128: ni doble línea, ni remate, ni proyección en sección."""
    from arquitectura.automatic_elevations import Source
    from arquitectura.planar_geometry import Cut
    from arquitectura.sections import build_section
    from arquitectura.slabs import Slab
    doc = new_doc()
    document = shim(doc)
    add(document, Ceiling(((0, 0), (6, 0), (6, 4), (0, 4)),
                          'desmontable', 2.30,
                          holes=(((2, 0), (4, 0), (4, 4), (2, 4)),)))
    source = Source('k', 'Nivel 0', 1.0, None, (), None, 2.7, 0.3,
                    slabs=(Slab(((0., 0.), (6., 0.), (6., 4.), (0., 4.)),
                                thickness_m=.3).checked(),))
    assert not hasattr(source, 'ceilings')
    for cut in (Cut((-1, 2), (7, 2)), Cut((3, -1), (3, 5))):
        result = build_section(document, [source], cut,
                               extras=[((), None)])
        assert not [l for l in result.lines if l[2] == LAYER]
        assert not [l for l in result.lines
                    if abs(l[0][1] - 2.30) < 1e-6
                    and abs(l[1][1] - 2.30) < 1e-6]


def test_old_drawing_without_ceilings_opens():
    doc = new_doc()
    assert read_ceilings(doc.modelspace()) == []
    assert collect(shim(doc)) == ()


def _plugin_context(document):
    """Doble fiel del PluginContext de IngeCAD 0.8.3: host y echo, SIN
    services (eso es del ToolContext). El comando ARCHCEILINGCATALOG lo
    recibe tal cual; pedir ctx.services reventaba antes de abrir nada."""
    said = []

    class Host:
        pass

    host = Host()
    host.document = document

    class PluginContext:
        def __init__(self):
            self.host = host
            self.echo = said.append

        @property
        def document(self):
            return getattr(self.host, 'document', None)

        def start_tool(self, name):
            said.append(('tool', name))

    return PluginContext(), said


def _fake_qt(monkeypatch):
    """PySide6 mínimo: el diálogo se construye y exec() devuelve cancelado."""
    import sys
    import types

    class Signal:
        def connect(self, *_a):
            pass

        def __call__(self, *_a, **_k):
            return Signal()

    class Meta(type):
        def __getattr__(cls, _name):
            return 1

    class Widget(metaclass=Meta):
        def __init__(self, *_a, **_k):
            pass

        def __getattr__(self, _name):
            return Signal()

        def exec(self):
            return 0  # QDialog.Rejected

        def currentItem(self):
            return None

        def currentData(self):
            return None

        def isChecked(self):
            return False

        def value(self):
            return 2.30

    qtcore = types.ModuleType('PySide6.QtCore')
    qtcore.Qt = Widget
    qtcore.QSize = lambda *a: a
    qtcore.QPointF = lambda *a: a
    qtcore.QRectF = lambda *a: a
    qtgui = types.ModuleType('PySide6.QtGui')
    for name in ('QIcon', 'QPainter', 'QColor', 'QPen', 'QPixmap',
                 'QPolygonF'):
        setattr(qtgui, name, Widget)
    qtwidgets = types.ModuleType('PySide6.QtWidgets')
    for name in ('QDialog', 'QVBoxLayout', 'QLabel', 'QListWidget',
                 'QListWidgetItem', 'QDialogButtonBox',
                 'QAbstractItemView', 'QFormLayout', 'QComboBox',
                 'QMessageBox', 'QCheckBox', 'QDoubleSpinBox'):
        setattr(qtwidgets, name, Widget)
    pyside = types.ModuleType('PySide6')
    pyside.QtCore, pyside.QtGui, pyside.QtWidgets = qtcore, qtgui, qtwidgets
    for name, module in (('PySide6', pyside), ('PySide6.QtCore', qtcore),
                         ('PySide6.QtGui', qtgui),
                         ('PySide6.QtWidgets', qtwidgets)):
        monkeypatch.setitem(sys.modules, name, module)


def test_catalog_opens_with_plugin_context(monkeypatch):
    _fake_qt(monkeypatch)
    from arquitectura.ceiling_catalog import show_catalog
    ctx, said = _plugin_context(shim(new_doc()))
    assert not hasattr(ctx, 'services')
    show_catalog(ctx)  # cancelado en el diálogo: no arranca herramienta
    assert said == []


def test_catalog_without_drawing_warns_in_plain_words(monkeypatch):
    _fake_qt(monkeypatch)
    from arquitectura.ceiling_catalog import show_catalog
    ctx, said = _plugin_context(None)
    show_catalog(ctx)
    assert said and 'dibujo' in str(said[0]).lower()


def _tool(document, mode, kind='fijo', height=None):
    """CeilingTool con ToolContext fiel: services.document/window, echo,
    execute, finish y prompt (la base real de IngeCAD pone prompt)."""
    from arquitectura.tools_ceilings import CeilingTool
    said, prompts = [], []

    class Services:
        pass

    services = Services()
    services.document = document
    services.window = None

    class Ctx:
        pass

    ctx = Ctx()
    ctx.services = services
    ctx.echo = said.append
    ctx.execute = lambda command: command.do(document)
    ctx.finish = lambda: said.append('finish')
    tool = object.__new__(CeilingTool)
    tool.ctx = ctx
    tool.prompt = prompts.append
    # El catálogo deja tipo/altura/modo pendientes para la herramienta.
    import arquitectura.structure_catalog as structure_catalog
    original = structure_catalog.take_dimensions
    structure_catalog.take_dimensions = lambda *_a: (kind, height, mode)
    try:
        tool.start()
    finally:
        structure_catalog.take_dimensions = original
    return tool, said, prompts


def test_tool_rectangle_two_corners_preview_pairs():
    doc = new_doc()
    document = shim(doc)
    tool, said, _prompts = _tool(document, 'rect')
    assert tool.entity_picker is False
    tool.on_point((0, 0))
    assert tool.ortho_applies() is False  # esquina opuesta libre
    segments = tool.preview_segments((4, 3))
    # Pares de puntos ((x1,y1),(x2,y2)), no tuplas planas: con planas
    # el repintado de IngeCAD reventaba y el puntero desaparecía.
    assert segments == [((0.0, 0.0), (4.0, 0.0)), ((4.0, 0.0), (4.0, 3.0)),
                        ((4.0, 3.0), (0.0, 3.0)), ((0.0, 3.0), (0.0, 0.0))]
    tool.on_point((4, 3))
    found = read_ceilings(doc.modelspace())
    assert len(found) == 1
    assert math.isclose(found[0][1].area_m2(1.0), 12.0)
    assert 'finish' in said


def test_tool_polyline_points_preview_pairs_and_close():
    doc = new_doc()
    document = shim(doc)
    tool, said, _prompts = _tool(document, 'poly', 'exterior', 2.30)
    tool.on_point((0, 0))
    segments = tool.preview_segments((5, 0))
    assert segments == [((0.0, 0.0), (5.0, 0.0))]
    tool.on_point((5, 0))
    segments = tool.preview_segments((5, 4))
    assert all(len(seg) == 2 and len(seg[0]) == 2 for seg in segments)
    assert segments[-1] == ((5.0, 4.0), (0.0, 0.0))  # cierre a la vista
    tool.on_point((5, 4))
    tool.on_point((0, 4))
    tool.on_enter()
    found = read_ceilings(doc.modelspace())
    assert len(found) == 1
    assert found[0][1].kind == 'exterior'
    assert math.isclose(found[0][1].area_m2(1.0), 20.0)
    assert 'finish' in said


def test_tool_room_click_existing_room():
    doc = new_doc()
    document = shim(doc)
    _room(document, ((0, 0), (3, 0), (3, 2), (0, 2)))
    tool, said, _prompts = _tool(document, 'room', 'desmontable', 2.30)
    assert tool.entity_picker is True  # punto crudo, sin imán al muro
    assert tool.ortho_applies() is False
    tool.on_point((1.5, 1.0))
    found = read_ceilings(doc.modelspace())
    assert len(found) == 1
    assert found[0][1].room_handle is not None
    assert math.isclose(found[0][1].area_m2(1.0), 6.0)


def test_tool_room_click_detects_enclosure_without_room(monkeypatch):
    # Plano solo con muros, sin estancias creadas (MODELO DE PRUEBAS):
    # el clic debe detectar el recinto cerrado entre muros.
    import arquitectura.roomdetect as roomdetect
    from types import SimpleNamespace
    monkeypatch.setattr(
        roomdetect, 'room_boundary_at',
        lambda *_a, **_k: SimpleNamespace(
            points=((0, 0), (4, 0), (4, 3), (0, 3)), bulges=(0, 0, 0, 0)))
    doc = new_doc()
    document = shim(doc)
    tool, said, _prompts = _tool(document, 'room')
    tool.on_point((2, 1.5))
    found = read_ceilings(doc.modelspace())
    assert len(found) == 1
    assert found[0][1].room_handle is None
    assert math.isclose(found[0][1].area_m2(1.0), 12.0)


def test_tool_room_click_outside_warns_and_stays(monkeypatch):
    import arquitectura.roomdetect as roomdetect

    def _none(*_a, **_k):
        raise ValueError('No closed room boundary was found.')

    monkeypatch.setattr(roomdetect, 'room_boundary_at', _none)
    doc = new_doc()
    document = shim(doc)
    tool, said, prompts = _tool(document, 'room')
    tool.on_point((50, 50))
    assert read_ceilings(doc.modelspace()) == []
    assert any('estancia' in str(s) for s in said)
    assert tool._active  # sigue esperando, no muere en silencio


def test_ceiling_hole_discounts_area_hatch_and_roundtrip():
    doc = new_doc()
    document = shim(doc)
    hole = ((1, 1), (3, 1), (3, 2), (1, 2))  # pilar de 2 m²
    from ezdxf.entities import LWPolyline
    from arquitectura.pillars import rectangular_points
    rect = LWPolyline.new(dxfattribs={'layer': 'ARQ-PILARES'})
    rect.set_points(rectangular_points((2, 1.5), 2, 1, 0, 'center'),
                    format='xy')
    rect.closed = True
    _pillar(doc, rect, 'rectangular')
    command = add(document, Ceiling(((0, 0), (6, 0), (6, 4), (0, 4)),
                                    'fijo', None, holes=(hole,)))
    found = read_ceilings(doc.modelspace())
    assert len(found) == 1
    assert found[0][1].holes == (tuple((float(x), float(y)) for x, y in hole),)
    assert math.isclose(found[0][1].area_m2(1.0), 22.0)
    block = doc.blocks.get(command.entity.dxf.name)
    hatch = next(e for e in block if e.dxftype() == 'HATCH')
    assert len(hatch.paths) == 2  # contorno + hueco de pilar
    contours = [e for e in block if e.dxftype() == 'LWPOLYLINE']
    assert len(contours) == 2
    text = '\n'.join(table_lines(collect(document)))
    assert 'FALSO TECHO FIJO = 22.00 m²' in text


def test_pillar_hole_clipped_to_ceiling_outline():
    from arquitectura.ceilings import _clip_hole, polygon_area
    # Habitación en L, pilar cruzando el retranqueo y pegado abajo.
    room = ((0, 0), (6, 0), (6, 2), (3, 2), (3, 4), (0, 4))
    stair = ((2, 0), (4, 0), (4, 3), (2, 3))
    pieces = _clip_hole(stair, room)
    area = sum(abs(polygon_area(p)) for p in pieces)
    assert math.isclose(area, 5.0)  # 2x2 abajo + 1x1 arriba
    # Pilar entero dentro: hueco tal cual.
    inside = ((1, 1), (2, 1), (2, 3), (1, 3))
    assert _clip_hole(inside, room) == (inside,)
    # Fuera: sin hueco.
    assert _clip_hole(((10, 10), (11, 10), (11, 11), (10, 11)), room) == ()
    # Pilar pegado al borde, cara coincidente al milímetro con el
    # contorno del techo: el hueco debe detectarse igual.
    ceiling = ((8.229277248055274, 13.81675523544651),
               (8.079277248055273, 13.81675523544651),
               (8.079277248055273, 13.966755235446511),
               (3.7503191030469365, 13.966755235446511),
               (3.7503191030469365, 13.81675523544651),
               (3.600319103046937, 13.81675523544651),
               (3.6003191030469353, 8.216755235446513),
               (3.7503191030469365, 8.216755235446513),
               (3.7503191030469365, 7.816755235446512),
               (3.6003191030469353, 7.816755235446512),
               (3.6003191030469353, 3.7167552354465094),
               (3.7503191030469347, 3.7167552354465094),
               (3.750319103046934, 3.566755235446511),
               (8.079277248055273, 3.566755235446511),
               (8.079277248055273, 3.716755235446511),
               (8.229277248055274, 3.716755235446511),
               (8.229277248055274, 7.816755235446512),
               (8.079277248055273, 7.816755235446512),
               (8.079277248055273, 8.216755235446513),
               (8.229277248055274, 8.216755235446513))
    stair = ((4.600319103046935, 7.26675523544651),
             (4.600319103046935, 4.566755235446511),
             (6.400319103046935, 4.566755235446511),
             (6.400319103046935, 3.566755235446511),
             (3.6003191030469353, 3.566755235446511),
             (3.6003191030469353, 7.26675523544651))
    pieces = _clip_hole(stair, ceiling)
    assert pieces
    area = sum(abs(polygon_area(p)) for p in pieces)
    assert area > 5.0  # huella dentro del techo


def _label(doc, command):
    block = doc.blocks.get(command.entity.dxf.name)
    texts = [e for e in block if e.dxftype() == 'TEXT']
    assert len(texts) == 2  # h= y, debajo, la superficie
    return texts[0]


def test_height_label_mini_color8_centered():
    doc = new_doc(); document = shim(doc)
    command = add(document, Ceiling(((0, 0), (4, 0), (4, 3), (0, 3)),
                                    'desmontable', 2.30))
    text = _label(doc, command)
    assert text.dxf.text == 'h=2.30'
    assert text.dxf.color == 8
    assert math.isclose(text.dxf.height, 0.12)
    # Centrado en la polilínea (marco local del bloque: origen en (0,0));
    # el par h=/superficie queda centrado en el centro del techo.
    assert math.isclose(text.dxf.align_point.x, 2.0, abs_tol=1e-6)
    assert math.isclose(text.dxf.align_point.y, 1.5 + 0.675 * 0.12,
                        abs_tol=1e-6)
    # Fijo automático sin proyecto: 2,70 - 0,05 = h=2.65.
    fijo = add(document, Ceiling(((5, 0), (9, 0), (9, 3), (5, 3)), 'fijo'))
    assert _label(doc, fijo).dxf.text == 'h=2.65'
    # Al editar la altura, el texto se actualiza.
    EditCeiling(document, command.entity,
                Ceiling(((0, 0), (4, 0), (4, 3), (0, 3)),
                        'desmontable', 2.50)).do(document)
    block = doc.blocks.get(command.entity.dxf.name)
    assert [e.dxf.text for e in block if e.dxftype() == 'TEXT'] == ['h=2.50', '12.00 m²']


def test_height_label_avoids_pillar_hole():
    from arquitectura.ceilings import label_point
    ceiling = Ceiling(((0, 0), (6, 0), (6, 4), (0, 4)), 'fijo', None,
                      holes=(((2, 1), (4, 1), (4, 3), (2, 3)),))
    x, y = label_point(ceiling)
    assert not (2 < x < 4 and 1 < y < 3)
    assert 0 < x < 6 and 0 < y < 4


def _pillar(doc, entity, shape):
    import json
    if 'INGECAD_ARCH' not in doc.appids:
        doc.appids.new('INGECAD_ARCH')
    if 'ARQ-PILARES' not in doc.layers:
        doc.layers.add('ARQ-PILARES')
    entity.set_xdata('INGECAD_ARCH', [(1000, json.dumps(
        {'schema': 2, 'type': 'pillar', 'shape': shape}))])
    doc.modelspace().add_entity(entity)
    return entity


def test_pillars_discounted_stairs_not():
    from ezdxf.entities import Circle, LWPolyline
    from arquitectura.ceilings import with_pillar_holes, refresh_pillar_holes
    from arquitectura.pillars import rectangular_points
    doc = new_doc(); document = shim(doc)
    rect = LWPolyline.new(dxfattribs={'layer': 'ARQ-PILARES'})
    rect.set_points(rectangular_points((2, 2), .3, .4, 0, 'center'),
                    format='xy')
    rect.closed = True
    _pillar(doc, rect, 'rectangular')
    circ = Circle.new(dxfattribs={'layer': 'ARQ-PILARES'})
    circ.dxf.center = (4.5, 2, 0); circ.dxf.radius = 0.15
    _pillar(doc, circ, 'circular')
    # Pilar pegado al borde izquierdo: solo descuenta lo de dentro.
    edge = LWPolyline.new(dxfattribs={'layer': 'ARQ-PILARES'})
    edge.set_points(rectangular_points((0, 2), .4, .4, 0, 'center'),
                    format='xy')
    edge.closed = True
    _pillar(doc, edge, 'rectangular')
    ceiling = with_pillar_holes(
        document, Ceiling(((0, 0), (6, 0), (6, 4), (0, 4)), 'fijo'))
    # 24 - 0,12 (rect) - pi*0,15^2 (circular) - 0,08 (medio pilar).
    expected = 24 - 0.12 - math.pi * 0.15 ** 2 - 0.08
    assert math.isclose(ceiling.area_m2(1.0), expected, abs_tol=0.001)
    assert len(ceiling.holes) == 3
    # Sin pilares en el dibujo, ningún descuento (la escalera no cuenta).
    doc2 = new_doc(); document2 = shim(doc2)
    plain = with_pillar_holes(
        document2, Ceiling(((0, 0), (6, 0), (6, 4), (0, 4)), 'fijo'))
    assert plain.holes == ()
    assert math.isclose(plain.area_m2(1.0), 24.0)
    # Techo antiguo con hueco de escalera guardado: al recalcular el
    # cuadro lo pierde y gana el de pilares, sin rehacerlo.
    old = Ceiling(((0, 0), (6, 0), (6, 4), (0, 4)), 'fijo', None,
                  holes=(((1, 1), (3, 1), (3, 2), (1, 2)),))
    add(document, old)
    text = '\n'.join(table_lines(collect(document)))
    assert f'FALSO TECHO FIJO = {expected:.2f} m²' in text
    refreshed = refresh_pillar_holes(document2, (old,))[0]
    assert refreshed.holes == ()
    assert math.isclose(refreshed.area_m2(1.0), 24.0)


def _block_texts(doc, insert):
    return [e for e in doc.blocks.get(insert.dxf.name)
            if e.dxftype() == 'TEXT']


def test_area_label_under_height_label():
    doc = new_doc(); document = shim(doc)
    command = add(document, Ceiling(
        ((0, 0), (4, 0), (4, 3), (0, 3)), 'desmontable', 2.30,
        holes=(((1, 1), (2, 1), (2, 2), (1, 2)),)))
    texts = _block_texts(doc, command.entity)
    assert [t.dxf.text for t in texts] == ['h=2.30', '11.00 m²']
    assert all(t.dxf.color == 8 for t in texts)
    assert texts[0].dxf.height == texts[1].dxf.height
    # La superficie va debajo del h=, centrada con él.
    assert texts[1].dxf.insert.y < texts[0].dxf.insert.y
    assert math.isclose(texts[0].dxf.insert.x, texts[1].dxf.insert.x)
    # Al editar la altura, el h= sigue y la superficie se queda.
    _entity, ceiling = read_ceilings(doc.modelspace())[0]
    EditCeiling(document, command.entity,
                replace(ceiling, height_m=2.50)).do(document)
    texts = _block_texts(doc, command.entity)
    assert [t.dxf.text for t in texts] == ['h=2.50', '11.00 m²']


def test_table_block_like_screenshot_and_updates():
    from arquitectura.ceiling_table import (
        AddCeilingTableCommand, ceiling_table_plan, apply_ceiling_table,
        BLUE_RGB)
    from arquitectura.ceilings import FILL_RGB
    doc = new_doc(); document = shim(doc)
    add(document, Ceiling(((0, 0), (10, 0), (10, 7), (0, 7)), 'fijo', None,
                          level_name='Nivel 0'))
    add(document, Ceiling(((0, 8), (2, 8), (2, 10), (0, 10)),
                          'desmontable', 2.30, level_name='Nivel 0'))
    command = AddCeilingTableCommand(document, (20, 10))
    command.do(document)
    insert = command.entity
    assert insert.dxftype() == 'INSERT'
    block = doc.blocks.get(insert.dxf.name)
    texts = [e.dxf.text for e in block if e.dxftype() == 'TEXT']
    assert texts[:2] == ['CUADRO DE SUPERFICIES', 'DE FALSOS TECHOS']
    assert 'FALSO TECHO FIJO = 70.00 m²' in texts
    assert 'FALSO TECHO DESMONTABLE = 4.00 m²' in texts
    assert texts[-1] == 'TOTAL FALSOS TECHOS = 74.00 m²'
    # Recuadro cerrado y pastilla por tipo con su color.
    boxes = [e for e in block if e.dxftype() == 'LWPOLYLINE' and e.closed]
    assert len(boxes) == 3  # recuadro + 2 pastillas
    pills = [e for e in block if e.dxftype() == 'HATCH']
    assert len(pills) == 2
    title = next(e for e in block if e.dxftype() == 'TEXT')
    row = next(e for e in block if e.dxftype() == 'TEXT'
               and e.dxf.text.startswith('FALSO'))
    assert title.dxf.height > row.dxf.height
    blue = (BLUE_RGB[0] << 16) | (BLUE_RGB[1] << 8) | BLUE_RGB[2]
    assert title.dxf.true_color == blue
    # Sin cambios no hay actualización; al añadir un techo, el cuadro
    # se regenera en su sitio conservando la posición.
    assert ceiling_table_plan(document).changes == ()
    insert.dxf.insert = (25, 12, 0)
    add(document, Ceiling(((0, 12), (5, 12), (5, 16), (0, 16)),
                          'exterior', 2.30, level_name='Nivel 0'))
    plan = ceiling_table_plan(document)
    assert len(plan.changes) == 1
    apply_ceiling_table(document, plan)
    assert tuple(insert.dxf.insert)[:2] == (25, 12)
    texts = [e.dxf.text for e in doc.blocks.get(insert.dxf.name)
             if e.dxftype() == 'TEXT']
    assert 'FALSO TECHO DE EXTERIOR = 20.00 m²' in texts
    assert texts[-1] == 'TOTAL FALSOS TECHOS = 94.00 m²'
    assert len([e for e in doc.blocks.get(insert.dxf.name)
                if e.dxftype() == 'HATCH']) == 3
    assert ceiling_table_plan(document).changes == ()
    command.undo(document)


def test_legacy_mtext_table_converts_to_block():
    import json
    from arquitectura.ceiling_table import (
        APPID, ceiling_table_plan, apply_ceiling_table)
    doc = new_doc(); document = shim(doc)
    add(document, Ceiling(((0, 0), (4, 0), (4, 3), (0, 3)), 'fijo', None,
                          level_name='Nivel 0'))
    if APPID not in doc.appids:
        doc.appids.new(APPID)
    legacy = doc.modelspace().add_mtext(
        'CUADRO DE SUPERFICIES DE FALSOS TECHOS',
        dxfattribs={'insert': (10, 8), 'char_height': 0.3,
                    'layer': 'ARQ-ROTULOS'})
    recipe = {'schema': 1, 'type': 'ceiling-area-table',
              'self': legacy.dxf.handle}
    legacy.set_xdata(APPID, [(1000, json.dumps(recipe))])
    plan = ceiling_table_plan(document)
    assert len(plan.changes) == 1
    changed = apply_ceiling_table(document, plan)
    assert len(changed) == 1
    insert = changed[0]
    assert insert.dxftype() == 'INSERT'
    assert tuple(insert.dxf.insert)[:2] == (10, 8)
    assert not legacy.is_alive
    texts = [e.dxf.text for e in doc.blocks.get(insert.dxf.name)
             if e.dxftype() == 'TEXT']
    assert 'FALSO TECHO FIJO = 12.00 m²' in texts
    assert ceiling_table_plan(document).changes == ()


def test_table_box_wraps_texts_and_old_table_resizes():
    import hashlib
    import json
    from arquitectura.ceiling_table import (
        APPID, AddCeilingTableCommand, _font_measure, _recipe_tags,
        apply_ceiling_table, ceiling_table_plan, table_layout, table_rows)
    doc = new_doc(); document = shim(doc)
    measure = _font_measure(document)
    # Números del pantallazo de Alfonso (dev.132): el recuadro se
    # quedaba más pequeño que título y filas.
    groups = (('Nivel 0', {'fijo': 98.22, 'desmontable': 7.66,
                           'exterior': 22.76}),)
    width, _height, items = table_layout(groups, 0.3, measure)
    for item in items:
        if item[0] == 'text':
            _tag, x, _y, th, text = item
            assert x + measure(text, th) < width
    # Antes el ancho salía de estimar 0,62 por carácter (~25,7 altos).
    assert width / 0.3 > 31
    # Con varias plantas y subtotales también envuelve todo.
    multi = (('Planta baja', {'fijo': 98.22, 'desmontable': 7.66,
                              'exterior': 22.76}),
             ('Planta primera', {'fijo': 1234.56, 'desmontable': 0.0,
                                 'exterior': 345.67}))
    width, _height, items = table_layout(multi, 0.3, measure)
    for item in items:
        if item[0] == 'text':
            _tag, x, _y, th, text = item
            assert x + measure(text, th) < width
    # Un cuadro ya insertado con la firma antigua se redimensiona
    # solo al actualizarse, conservando su posición.
    add(document, Ceiling(((0, 0), (10, 0), (10, 7), (0, 7)), 'fijo', None,
                          level_name='Nivel 0'))
    command = AddCeilingTableCommand(document, (20, 10))
    command.do(document)
    insert = command.entity
    insert.dxf.insert = (25, 12, 0)

    def box_width():
        block = doc.blocks.get(insert.dxf.name)
        return max(point[0] for e in block if e.dxftype() == 'LWPOLYLINE'
                   for point in e.get_points())
    new_width = box_width()
    old_sig = hashlib.sha1(json.dumps(
        [table_rows(command.groups), round(command.height, 9)],
        ensure_ascii=False).encode('utf-8')).hexdigest()[:16]
    insert.set_xdata(APPID, _recipe_tags(insert.dxf.handle, old_sig))
    plan = ceiling_table_plan(document)
    assert len(plan.changes) == 1
    apply_ceiling_table(document, plan)
    assert tuple(insert.dxf.insert)[:2] == (25, 12)
    assert box_width() == new_width
    assert ceiling_table_plan(document).changes == ()


def test_exterior_no_imprime_negro_con_ctb():
    # El marrón antiguo (216, 190, 170) caía al imprimir con CTB en
    # el ACI más cercano 9, una plumilla que imprime en negro: la
    # masa de exterior salía negra en el PDF de Alfonso aunque en
    # pantalla se veía marrón (y así entraba al reimportar el PDF).
    from ezdxf.colors import aci2rgb
    from arquitectura.ceilings import FILL_RGB
    for kind, rgb in FILL_RGB.items():
        nearest = min(range(1, 256), key=lambda aci: sum(
            (a - b) ** 2 for a, b in zip(aci2rgb(aci), rgb)))
        assert nearest not in (7, 9, 40, 153), (kind, rgb, nearest)
    # Un techo de exterior ya dibujado con el marrón antiguo se
    # regenera con el nuevo al sincronizar, sin tocar su geometría.
    doc = new_doc(); document = shim(doc)
    command = add(document, Ceiling(
        ((0, 0), (4, 0), (4, 3), (0, 3)), 'exterior', 2.30))
    block = doc.blocks.get(command.entity.dxf.name)
    hatch = next(e for e in block if e.dxftype() == 'HATCH')
    old = (216 << 16) | (190 << 8) | 170
    hatch.dxf.true_color = old
    doc.layers.get(FILL_LAYERS['exterior']).dxf.true_color = old
    plan = sync_plan(document)
    assert len(plan.changes) == 1
    apply_sync(document, plan)
    block = doc.blocks.get(command.entity.dxf.name)
    hatch = next(e for e in block if e.dxftype() == 'HATCH')
    new = (FILL_RGB['exterior'][0] << 16
           | FILL_RGB['exterior'][1] << 8 | FILL_RGB['exterior'][2])
    assert hatch.dxf.true_color == new
    assert doc.layers.get(
        FILL_LAYERS['exterior']).dxf.true_color == new
    # Ya migrado, sincronizar no vuelve a tocarlo.
    assert not sync_plan(document).changes
