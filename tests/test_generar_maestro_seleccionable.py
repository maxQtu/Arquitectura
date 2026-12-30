"""Lo generado en el maestro se puede seleccionar sin reabrir.

Generar en el maestro escribía las vistas directamente en el dibujo,
sin pasar por el historial de IngeCAD: su índice de selección (y el de
imanes) nunca se enteraba y lo generado no se podía seleccionar ni
mover hasta cerrar y reabrir.  Ahora va como comando con
``needs_regen`` ejecutado con ``ctx.execute``, igual que Actualizar
vistas en un DXF aparte, y el anfitrión invalida sus índices y
regenera.
"""
import ezdxf

import arquitectura.automatic_views_2d as views
from arquitectura.automatic_views_2d import (
    MASTER_RECORD, VIEW_APPID, GenerateInMasterCommand, ViewOptions)
from arquitectura.view_open_notice import update_master


class _Doc:
    def __init__(self, doc, path=None):
        self.doc = doc
        self.path = path
        self.dirty = False


def _tagged(doc):
    return [e for e in doc.modelspace() if e.has_xdata(VIEW_APPID)]


def _fake_generate(monkeypatch, at=(10, 10)):
    """generate_in_master de mentira: una línea etiquetada y la receta."""
    def fake(document, prepared, options, progress=None):
        drawing = document.doc
        for entity in _tagged(drawing):
            drawing.modelspace().delete_entity(entity)
        if VIEW_APPID not in drawing.appids:
            drawing.appids.new(VIEW_APPID)
        line = drawing.modelspace().add_line(at, (at[0] + 4, at[1]))
        line.set_xdata(VIEW_APPID, [(1000, 'Alzado Norte')])
        record = drawing.rootdict.get(MASTER_RECORD)
        if record is None:
            record = drawing.rootdict.add_xrecord(MASTER_RECORD)
        record.reset([(1, '{"version": 2}')])
        document.dirty = True
        return (('Alzado Norte', 1),), ()
    monkeypatch.setattr(views, 'generate_in_master', fake)


def test_command_needs_regen_so_host_refreshes_pick_index(monkeypatch):
    _fake_generate(monkeypatch)
    document = _Doc(ezdxf.new('R2018'))
    command = GenerateInMasterCommand(
        document, prepared=None, options=ViewOptions(('Norte',), (), ()))
    # El contrato que hace que IngeCAD invalide selección/imanes y
    # regenere tras ejecutar: sin esto, lo generado no se selecciona.
    assert command.needs_regen is True
    command.do(document)
    assert command.counts == (('Alzado Norte', 1),)
    assert len(_tagged(document.doc)) == 1


def test_command_undo_restores_previous_views_and_record(monkeypatch):
    _fake_generate(monkeypatch, at=(20, 20))
    doc = ezdxf.new('R2018')
    doc.appids.new(VIEW_APPID)
    old = doc.modelspace().add_line((0, 0), (4, 0))
    old.set_xdata(VIEW_APPID, [(1000, 'Alzado Norte')])
    doc.rootdict.add_xrecord(MASTER_RECORD).reset([(1, '{"version": 1}')])
    document = _Doc(doc)
    command = GenerateInMasterCommand(
        document, prepared=None, options=ViewOptions(('Norte',), (), ()))
    command.do(document)
    assert [e.dxf.start.x for e in _tagged(doc)] == [20]
    command.undo(document)
    restored = _tagged(doc)
    assert len(restored) == 1
    assert restored[0].dxf.start.x == 0
    record = doc.rootdict.get(MASTER_RECORD)
    assert ''.join(t.value for t in record.tags) == '{"version": 1}'
    # Rehacer genera otra vez en el mismo sitio.
    command.do(document)
    assert [e.dxf.start.x for e in _tagged(doc)] == [20]


def test_command_undo_first_generation_leaves_no_trace(monkeypatch):
    _fake_generate(monkeypatch)
    document = _Doc(ezdxf.new('R2018'))
    command = GenerateInMasterCommand(
        document, prepared=None, options=ViewOptions(('Norte',), (), ()))
    command.do(document)
    command.undo(document)
    assert _tagged(document.doc) == []
    assert MASTER_RECORD not in document.doc.rootdict


def test_update_master_runs_views_through_execute(monkeypatch, tmp_path):
    """La ventanita de cambios también: nada de escribir por libre."""
    _fake_generate(monkeypatch)
    monkeypatch.setattr(views, 'prepare', lambda path: None)
    monkeypatch.setattr(
        views, 'master_options',
        lambda drawing: ViewOptions(('Norte',), (), ()))
    document = _Doc(ezdxf.new('R2018'), path=tmp_path / 'maestro.dxf')
    executed = []

    def host_execute(command):
        executed.append(command)
        command.do(document)

    warnings = update_master(document, views=True, memory=False,
                             execute=host_execute)
    assert warnings == ()
    assert len(executed) == 1
    assert isinstance(executed[0], GenerateInMasterCommand)
    assert executed[0].needs_regen is True
    assert len(_tagged(document.doc)) == 1
