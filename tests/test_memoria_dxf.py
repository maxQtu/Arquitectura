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
