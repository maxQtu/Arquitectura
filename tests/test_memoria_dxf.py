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
    monkeypatch.setattr(sheet, 'reference_choices',
                        lambda master: [('Baja', 'AA'), ('Alta', 'BB')])
    recipe = {'plans': [{'handle': 'ZZ', 'name': 'Alta'},
                        {'handle': 'AA', 'name': 'Baja'}]}
    assert resolve_handles(object(), recipe) == ('BB', 'AA')
