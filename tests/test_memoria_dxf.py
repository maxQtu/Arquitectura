import ezdxf
from arquitectura.carpentry_sheet import (
    RECORD, _mark, _write_recipe, is_generated, master_path, read_recipe,
    resolve_handles,
)


def test_recipe_roundtrip():
    doc = ezdxf.new('R2018')
    recipe = {'version': 1, 'master': '/tmp/maestro.dxf',
              'plans': [{'handle': '5C', 'name': 'Baja'}], 'codes': []}
    _write_recipe(doc, recipe)
    assert read_recipe(doc) == recipe
    assert RECORD in doc.rootdict


def test_generated_marks_vs_manual():
    doc = ezdxf.new('R2018')
    space = doc.modelspace()
    plan = space.add_blockref('X', (0, 0)) if 'X' in doc.blocks else None
    doc.blocks.new('X')
    plan = space.add_blockref('X', (0, 0))
    _mark(plan, 'plan', 1)
    manual = space.add_line((0, 0), (1, 1))
    assert is_generated(plan)
    assert not is_generated(manual)


def test_master_path_fallback_next_to_sheet(tmp_path):
    master = tmp_path / 'maestro.dxf'
    master.write_text('x')
    recipe = {'version': 1, 'master': '/no/existe/maestro.dxf'}
    assert master_path(recipe, tmp_path / 'memoria.dxf') == master.resolve()


def test_resolve_handles_by_name(monkeypatch):
    import arquitectura.carpentry_sheet as sheet
    monkeypatch.setattr(sheet, 'Document', lambda doc, path=None: SimpleNamespace(doc=doc, path=path))
    monkeypatch.setattr(sheet, 'reference_choices',
                        lambda master: [('Baja', 'AA'), ('Alta', 'BB')])
    recipe = {'plans': [{'handle': 'ZZ', 'name': 'Alta'},
                        {'handle': 'AA', 'name': 'Baja'}]}
    assert resolve_handles(object(), recipe) == ('BB', 'AA')


def test_sheet_changed(monkeypatch, tmp_path):
    import arquitectura.carpentry_sheet as sheet
    from types import SimpleNamespace
    master_file = tmp_path / 'maestro.dxf'
    ezdxf.new('R2018').saveas(master_file)
    doc = ezdxf.new('R2018')
    recipe = {'version': 1, 'master': str(master_file),
              'plans': [{'handle': 'AA', 'name': 'Baja'}], 'codes': [],
              'signature': ['carpentry-v1', 1.0, 'None',
                            [['Baja', 'b', str(master_file), 1, 2, 3, [1.0]]]]}
    _write_recipe(doc, recipe)
    document = SimpleNamespace(doc=doc, path=tmp_path / 'memoria.dxf')
    monkeypatch.setattr(sheet, 'Document', lambda doc, path=None: SimpleNamespace(doc=doc, path=path))
    monkeypatch.setattr(sheet, 'reference_choices', lambda m: [('Baja', 'AA')])
    monkeypatch.setattr(sheet, 'signature', lambda m, h: [
        'carpentry-v1', 1.0, 'None',
        [['AA', 'b', str(master_file), 1, 2, 3, [1.0]]]])
    assert sheet.sheet_changed(document) is False
    monkeypatch.setattr(sheet, 'signature', lambda m, h: [
        'carpentry-v1', 1.0, 'None',
        [['AA', 'b', str(master_file), 9, 2, 3, [1.0]]]])
    assert sheet.sheet_changed(document) is True


def test_sheet_changed_unknown_without_signature_or_master(tmp_path):
    import arquitectura.carpentry_sheet as sheet
    from types import SimpleNamespace
    doc = ezdxf.new('R2018')
    document = SimpleNamespace(doc=doc, path=tmp_path / 'memoria.dxf')
    assert sheet.sheet_changed(document) is None
    _write_recipe(doc, {'version': 1, 'master': '/no/existe.dxf',
                        'plans': [{'handle': 'AA', 'name': 'Baja'}],
                        'codes': [], 'signature': ['x']})
    assert sheet.sheet_changed(document) is None


def test_reduced_plans_in_master_schedule_update_without_duplicates(monkeypatch):
    """Memoria en el maestro con plantas reducidas, como en el DXF aparte."""
    from types import SimpleNamespace
    import arquitectura.carpentry_schedule as cs
    import arquitectura.carpentry_sheet_labels as labels
    import arquitectura.facade_setup as facade
    from arquitectura.textactions import AddArchitectureTextCommand

    doc = ezdxf.new('R2018')
    doc.header['$INSUNITS'] = 6
    block = doc.blocks.new('B')
    for a, b in (((0, 0), (10, 0)), ((10, 0), (10, 8)),
                 ((10, 8), (0, 8)), ((0, 8), (0, 0))):
        block.add_line(a, b)
    insert = doc.modelspace().add_blockref('B', (20, 20))
    document = SimpleNamespace(doc=doc, dirty=False, revision=0,
                               active_layout=None, edit_block=None, path=None)
    monkeypatch.setattr(facade, 'reference_choices',
                        lambda d: [('Nivel 0', insert.dxf.handle)])
    monkeypatch.setattr(facade, 'read_level_setup', lambda d: None)
    monkeypatch.setattr(cs.xrefs, 'referenced_for_insert',
                        lambda d, e: SimpleNamespace(doc=doc), raising=False)
    monkeypatch.setattr(labels, 'add_plan_codes', lambda *a, **k: None)
    space = lambda self, document: document.doc.modelspace()
    monkeypatch.setattr(AddArchitectureTextCommand, 'space', space, raising=False)
    monkeypatch.setattr(cs.Schedule, 'space', space, raising=False)
    monkeypatch.setattr(cs, 'EraseCommand', lambda entities: None)

    def reduced():
        found = []
        for entity in doc.modelspace():
            tags = cs.read_member(entity)
            if tags and len(tags) >= 4 and tags[2].value in (
                    cs.PLAN_MARK, cs.PLAN_CAPTION_MARK):
                found.append(entity)
        return found

    command = cs.Schedule(document, (insert.dxf.handle,), (0., 0.), {}, (),
                          labels=False, reduced_plans=True)
    command.do(document)
    plans = [e for e in reduced()
             if cs.read_member(e)[2].value == cs.PLAN_MARK]
    captions = [e for e in reduced()
                if cs.read_member(e)[2].value == cs.PLAN_CAPTION_MARK]
    assert len(plans) == 1 and len(captions) == 1
    assert plans[0].dxf.xscale == 0.4
    assert captions[0].dxf.text == 'Nivel 0 · ×0,4'

    # Alfonso mueve la planta reducida y dibuja algo a mano: al actualizar
    # la planta conserva su sitio, no se duplica y lo manual sigue ahí.
    plans[0].translate(5, -3, 0)
    moved = (plans[0].dxf.insert.x, plans[0].dxf.insert.y)
    manual = doc.modelspace().add_line((0, 0), (1, 1))
    members = [e for e in doc.modelspace() if cs.read_member(e)]
    # EraseCommand del núcleo no está en el doble de tests: se retiran los
    # miembros a mano, como haría la actualización real.
    update = cs.Schedule(document, (insert.dxf.handle,), (0., 0.), {}, (),
                         labels=False, reduced_plans=True,
                         previous=(members, {}), ident=command.ident)
    update.old = None
    for entity in members:
        doc.modelspace().delete_entity(entity)
    update.do(document)
    plans = [e for e in reduced()
             if cs.read_member(e)[2].value == cs.PLAN_MARK]
    assert len(plans) == 1
    assert (plans[0].dxf.insert.x, plans[0].dxf.insert.y) == moved
    assert manual.is_alive
