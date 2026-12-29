# SPDX-License-Identifier: GPL-3.0-or-later
"""Falsos techos: creación, capas, estancia ligada, sección y cuadro."""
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


def test_create_by_rectangle_fill_layer_starts_off():
    doc = new_doc()
    document = shim(doc)
    command = add(document, Ceiling(((0, 0), (4, 0), (4, 3), (0, 3)), 'fijo'))
    assert doc.layers.get(FILL_LAYERS['fijo']).is_off()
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
    # Activating the fill in the placed plan is just turning the layer on.
    doc.layers.get(FILL_LAYERS['fijo']).on()
    assert not doc.layers.get(FILL_LAYERS['fijo']).is_off()
    command.undo(document)
    assert read_ceilings(doc.modelspace()) == []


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


def test_section_shows_ceiling_line_at_clear_height():
    from arquitectura.automatic_elevations import Source
    from arquitectura.planar_geometry import Cut
    from arquitectura.sections import build_section, CEILING_LAYER
    doc = new_doc()
    document = shim(doc)
    ceiling = Ceiling(((0, 0), (6, 0), (6, 4), (0, 4)), 'desmontable', 2.30)
    fijo = Ceiling(((0, 0), (6, 0), (6, 4), (0, 4)), 'fijo', None)
    # A wall so the cut has architectural content besides the ceilings.
    from arquitectura.axis_scene_dxf import read_scene
    source = Source('k', 'Nivel 0', 1.0, None, (), None, 2.7, 0.3,
                    ceilings=(ceiling, fijo))
    result = build_section(document, [source], Cut((3, -1), (3, 5)),
                           extras=[((), None)])
    lines = result.lines if hasattr(result, 'lines') else result[0]
    ceiling_zs = sorted({round(a[1], 6) for a, b, layer in lines
                         if layer == CEILING_LAYER})
    assert 2.30 in ceiling_zs
    assert 2.65 in ceiling_zs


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
    hole = ((1, 1), (3, 1), (3, 2), (1, 2))  # escalera de 2 m²
    command = add(document, Ceiling(((0, 0), (6, 0), (6, 4), (0, 4)),
                                    'fijo', None, holes=(hole,)))
    found = read_ceilings(doc.modelspace())
    assert len(found) == 1
    assert found[0][1].holes == (tuple((float(x), float(y)) for x, y in hole),)
    assert math.isclose(found[0][1].area_m2(1.0), 22.0)
    block = doc.blocks.get(command.entity.dxf.name)
    hatch = next(e for e in block if e.dxftype() == 'HATCH')
    assert len(hatch.paths) == 2  # contorno + hueco de escalera
    contours = [e for e in block if e.dxftype() == 'LWPOLYLINE']
    assert len(contours) == 2
    text = '\n'.join(table_lines(collect(document)))
    assert 'FALSO TECHO FIJO = 22.00 m²' in text


def test_stair_hole_clipped_to_ceiling_outline():
    from arquitectura.ceilings import _clip_hole, polygon_area
    # Habitación en L, escalera cruzando el retranqueo y pegada abajo.
    room = ((0, 0), (6, 0), (6, 2), (3, 2), (3, 4), (0, 4))
    stair = ((2, 0), (4, 0), (4, 3), (2, 3))
    pieces = _clip_hole(stair, room)
    area = sum(abs(polygon_area(p)) for p in pieces)
    assert math.isclose(area, 5.0)  # 2x2 abajo + 1x1 arriba
    # Escalera entera dentro: hueco tal cual.
    inside = ((1, 1), (2, 1), (2, 3), (1, 3))
    assert _clip_hole(inside, room) == (inside,)
    # Fuera: sin hueco.
    assert _clip_hole(((10, 10), (11, 10), (11, 11), (10, 11)), room) == ()
    # Escalera pegada al muro, borde coincidente al milímetro con el
    # contorno del techo (caso real _Vivienda de Prueba, dev.125: el
    # hueco no se detectaba y la línea cruzaba la escalera en sección).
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
    assert area > 5.0  # huella de la escalera dentro del techo


def test_section_ceiling_double_line_2cm_colour_153():
    from arquitectura.automatic_elevations import Source
    from arquitectura.planar_geometry import Cut
    from arquitectura.sections import build_section, AddSection, CEILING_LAYER, LAYERS
    assert LAYERS[CEILING_LAYER][0] == 153
    doc = new_doc()
    document = shim(doc)
    ceiling = Ceiling(((0, 0), (6, 0), (6, 4), (0, 4)), 'desmontable', 2.30,
                      holes=(((2, 0), (4, 0), (4, 4), (2, 4)),))
    source = Source('k', 'Nivel 0', 1.0, None, (), None, 2.7, 0.3,
                    ceilings=(ceiling,))
    # Corte vertical en x=3: cruza el hueco de escalera; en corte no hay
    # techo ahí, solo su línea inferior en proyección tras el corte.
    through_hole = build_section(document, [source], Cut((3, -1), (3, 5)),
                                 extras=[((), None)])
    hole_lines = [l for l in through_hole.lines if l[2] == CEILING_LAYER]
    assert hole_lines
    assert all(abs(l[0][1] - 2.30) < 1e-6 for l in hole_lines)
    # Corte horizontal en y=2: doble línea a 2,30 y 2,32, partida por el hueco.
    result = build_section(document, [source], Cut((-1, 2), (7, 2)),
                           extras=[((), None)])
    lines = result.lines if hasattr(result, 'lines') else result[0]
    ceiling_lines = [l for l in lines if l[2] == CEILING_LAYER]
    horizontals = [l for l in ceiling_lines
                   if abs(l[0][1] - l[1][1]) < 1e-9 and l[0][1] < 2.5]
    zs = sorted({round(a[1], 6) for a, _b, _l in horizontals})
    assert zs == [2.30, 2.32]
    # dos tramos x dos líneas en corte, más la inferior en proyección
    assert len([l for l in horizontals if abs(l[0][1] - 2.32) < 1e-9]) == 2
    AddSection.space = lambda self, doc: setattr(
        self, '_space', doc.doc.modelspace())
    command = AddSection(document, result, (0, 0))
    colours = {e.dxf.color for e in command.entities
               if e.dxftype() == 'LINE' and e.dxf.layer == CEILING_LAYER}
    assert colours == {153}


def test_section_ceiling_fascia_at_slab_opening_and_projection():
    """Remate vertical en el hueco de forjado y proyección limpia.

    Como el detalle de Alfonso: donde el falso techo termina junto al
    hueco de la escalera sube un remate hasta la cara superior del
    forjado; contra el contorno exterior (muro) no. En proyección solo
    van la línea inferior del techo y la superior del forjado.
    """
    from arquitectura.automatic_elevations import Source
    from arquitectura.planar_geometry import Cut
    from arquitectura.sections import build_section, CEILING_LAYER, BACK
    doc = new_doc()
    document = shim(doc)
    ceiling = Ceiling(((0, 0), (6, 0), (6, 4), (0, 4)), 'fijo', None,
                      holes=(((2, 1), (4, 1), (4, 3), (2, 3)),))
    source = Source('k', 'Nivel 0', 1.0, None, (), None, 2.7, 0.3,
                    ceilings=(ceiling,))
    result = build_section(document, [source], Cut((-1, 2), (7, 2)),
                           extras=[((), None)])
    lines = result.lines if hasattr(result, 'lines') else result[0]
    # Coordenadas de sección normalizadas: x desde el primer trazo.
    ceiling_lines = [l for l in lines if l[2] == CEILING_LAYER]
    verticals = [l for l in ceiling_lines if abs(l[0][0] - l[1][0]) < 1e-9]
    # Solo dos remates, en los bordes del hueco (x=2 y x=4 del plano,
    # 1 cm hacia el hueco), de la línea inferior (2,65) a la cara
    # superior del forjado (2,70 + 0,30 = 3,00). Nada en los extremos
    # del contorno, que terminan contra muro.
    assert len(verticals) == 2
    for (x, z0), (_x, z1), _layer in verticals:
        assert math.isclose(min(z0, z1), 2.65, abs_tol=1e-6)
        assert math.isclose(max(z0, z1), 3.00, abs_tol=1e-6)
    xs = sorted(round(l[0][0], 2) for l in verticals)
    assert xs[1] - xs[0] > 1.9  # separados por el ancho del hueco
    # Proyección tras el corte, sobre el hueco: una sola línea inferior
    # del techo a 2,65 cruzando el hueco, sin la superior a 2,67 ahí.
    # La línea inferior cubre el hueco en proyección (fusionada con los
    # tramos en corte a la misma cota, sin duplicados coincidentes).
    projected = [l for l in ceiling_lines
                 if abs(l[0][1] - 2.65) < 1e-6 and abs(l[1][1] - 2.65) < 1e-6
                 and min(l[0][0], l[1][0]) <= xs[0] + 0.02
                 and max(l[0][0], l[1][0]) >= xs[1] - 0.02]
    assert projected
    upper_over_hole = [l for l in ceiling_lines
                       if abs(l[0][1] - 2.67) < 1e-6
                       and min(l[0][0], l[1][0]) >= xs[0] - 0.02
                       and max(l[0][0], l[1][0]) <= xs[1] + 0.02]
    assert not upper_over_hole
    # Y la línea superior del forjado en proyección, a 3,00, en fondo.
    slab_top = [l for l in lines if l[2] == BACK
                and abs(l[0][1] - 3.00) < 1e-6 and abs(l[1][1] - 3.00) < 1e-6]
    assert slab_top


def _outline_tool(document, entity):
    """CeilingOutlineTool con ToolContext fiel (services.window/document)."""
    from arquitectura.tools_ceilings import CeilingOutlineTool
    said, prompts = [], []

    class Host:
        pass

    host = Host()
    host._arquitectura_edit_ceiling = entity.dxf.handle

    class Services:
        pass

    services = Services()
    services.document = document
    services.window = host

    class Ctx:
        pass

    ctx = Ctx()
    ctx.services = services
    ctx.echo = said.append
    ctx.execute = lambda command: command.do(document)
    ctx.finish = lambda: said.append('finish')
    tool = object.__new__(CeilingOutlineTool)
    tool.ctx = ctx
    tool.prompt = prompts.append
    tool.start()
    return tool, said, prompts


def test_outline_tool_move_add_remove_vertices():
    doc = new_doc()
    document = shim(doc)
    command = add(document, Ceiling(((0, 0), (4, 0), (4, 3), (0, 3)),
                                    'desmontable', 2.30,
                                    level_name='Nivel 0'))
    tool, said, _prompts = _outline_tool(document, command.entity)
    assert tool._active
    # Mover: clic cerca del vértice (4,3) y luego su nueva posición.
    tool.on_point((3.9, 2.9))
    segments = tool.preview_segments((5, 3))
    assert ((4.0, 0.0), (5.0, 3.0)) in segments  # vista previa en pares
    tool.on_point((5, 3))
    # Añadir un vértice en el lado inferior y quitarlo después.
    assert tool.on_option('Anadir')
    tool.on_point((2, 0))
    assert len(tool._points) == 5
    assert tool.on_option('Quitar')
    tool.on_point((2.1, 0.1))
    assert len(tool._points) == 4
    tool.on_enter()  # Terminar: un solo paso
    found = read_ceilings(doc.modelspace())
    assert len(found) == 1
    ceiling = found[0][1]
    assert ceiling.kind == 'desmontable'
    assert ceiling.height_m == 2.30
    assert ceiling.level_name == 'Nivel 0'
    assert (5.0, 3.0) in ceiling.points
    # Trapecio (0,0)-(4,0)-(5,3)-(0,3): (4+5)/2*3 = 13,5 m².
    assert math.isclose(ceiling.area_m2(1.0), 13.5)
    text = '\n'.join(table_lines(collect(document)))
    assert 'FALSO TECHO DESMONTABLE = 13.50 m²' in text
    assert 'finish' in said


def test_outline_tool_unlinks_room_and_warns():
    doc = new_doc()
    document = shim(doc)
    room = _room(document, ((0, 0), (3, 0), (3, 2), (0, 2)))
    entity, geometry, data = room_at_point(document, (1.5, 1.0))
    command = add(document, Ceiling(
        tuple(geometry.points), 'fijo', None, tuple(geometry.bulges),
        room_handle=str(entity.dxf.handle),
        room_id=str(data.get('room_id') or '') or None))
    tool, said, _prompts = _outline_tool(document, command.entity)
    assert any('ligado a la estancia' in str(s) for s in said)
    tool.on_point((2.9, 1.9))   # vértice (3,2)
    tool.on_point((3.5, 2))
    tool.on_enter()
    ceiling = read_ceilings(doc.modelspace())[0][1]
    assert ceiling.room_handle is None
    assert ceiling.room_id is None
    assert any('contorno propio' in str(s) for s in said)
    # Ya no sigue a la estancia aunque esta crezca.
    entity.set_points([(0, 0), (6, 0), (6, 2), (0, 2)], format='xy')
    assert sync_plan(document).changes == ()


def test_outline_tool_cancel_and_self_intersection():
    doc = new_doc()
    document = shim(doc)
    command = add(document, Ceiling(((0, 0), (4, 0), (4, 3), (0, 3)),
                                    'fijo'))
    tool, said, _prompts = _outline_tool(document, command.entity)
    tool.on_point((3.9, 0.1))   # vértice (4,0)
    tool.on_point((1, 4))       # cruzaría el lado superior
    tool.on_enter()
    assert tool._active  # avisa y no aplica un contorno cruzado
    assert any('cruza' in str(s) for s in said)
    tool.on_cancel()
    ceiling = read_ceilings(doc.modelspace())[0][1]
    assert math.isclose(ceiling.area_m2(1.0), 12.0)  # sin tocar


def test_ctrl_double_click_starts_outline_tool(monkeypatch):
    # PluginContext fiel: host y echo, SIN services.
    import arquitectura.plugin_hooks as hooks
    doc = new_doc()
    document = shim(doc)
    command = add(document, Ceiling(((0, 0), (4, 0), (4, 3), (0, 3)),
                                    'fijo'))
    monkeypatch.setattr(hooks, '_ctrl_pressed', lambda: True)
    monkeypatch.setattr(hooks, '_is_live_model_entity',
                        lambda *_a: True)
    monkeypatch.setattr(hooks, 'is_locked_by_architecture',
                        lambda *_a: False)
    # Manejadores anteriores al de techos: módulos dobles, sin núcleo.
    import sys
    import types
    for name, attr in (('arquitectura.managed_zones_ui', 'edit_zone'),
                       ('arquitectura.tools_replacefile',
                        'handle_double_click'),
                       ('arquitectura.tools_carpentry_schedule',
                        'handle_double_click'),
                       ('arquitectura.room_summary_ui',
                        'handle_double_click'),
                       ('arquitectura.room_table_ui',
                        'handle_double_click')):
        module = types.ModuleType(name)
        setattr(module, attr, lambda *_a: False)
        monkeypatch.setitem(sys.modules, name, module)
    ctx, said = _plugin_context(document)
    assert not hasattr(ctx, 'services')
    assert hooks.on_double_click(ctx, command.entity) is True
    assert ('tool', 'ARCHCEILINGEDITPOLY') in said
    assert ctx.host._arquitectura_edit_ceiling == command.entity.dxf.handle
