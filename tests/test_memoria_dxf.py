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
    assert captions[0].dxf.text == 'Nivel 0'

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


def test_reduced_plans_codes_only_inside_and_never_overlap(monkeypatch):
    """Códigos solo en las reducidas y niveles sin montarse (dev.134)."""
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
    inserts = [doc.modelspace().add_blockref('B', (20, 20)),
               doc.modelspace().add_blockref('B', (20, 40))]
    handles = tuple(e.dxf.handle for e in inserts)
    source_doc = ezdxf.new('R2018')
    for a, b in (((0, 0), (10, 0)), ((10, 0), (10, 8)),
                 ((10, 8), (0, 8)), ((0, 8), (0, 0))):
        source_doc.modelspace().add_line(a, b)
    document = SimpleNamespace(doc=doc, dirty=False, revision=0,
                               active_layout=None, edit_block=None, path=None)
    monkeypatch.setattr(facade, 'reference_choices',
                        lambda d: [('Nivel 0', handles[0]), ('Nivel 1', handles[1])])
    monkeypatch.setattr(facade, 'read_level_setup', lambda d: None)
    monkeypatch.setattr(cs.xrefs, 'referenced_for_insert',
                        lambda d, e: SimpleNamespace(doc=source_doc), raising=False)
    code_calls = []
    monkeypatch.setattr(labels, 'add_plan_codes',
                        lambda block, source, matrix, codes, *a, **k:
                        code_calls.append(list(codes)))
    space = lambda self, document: document.doc.modelspace()
    monkeypatch.setattr(AddArchitectureTextCommand, 'space', space, raising=False)
    monkeypatch.setattr(cs.Schedule, 'space', space, raising=False)
    class FakeDim:
        def __init__(self,document,*a,**k):
            self.document=document;self.dim=None
        def do(self,document):
            self.dim=document.doc.modelspace().add_line((0,0),(0,0))
        def undo(self,document):
            if self.dim is not None and self.dim.is_alive:
                document.doc.modelspace().delete_entity(self.dim)
    monkeypatch.setattr(cs,'add_arch_dimension',
                        lambda document,*a,**k: FakeDim(document))
    monkeypatch.setattr(cs.AddPlanBlock, 'space',
                        lambda self, document: setattr(self,'_space',document.doc.modelspace()) or self._space,
                        raising=False)
    monkeypatch.setattr(cs, 'EraseCommand', lambda entities: None)

    item = cs.Item(('B', 'tipo', 1.0), 'Barrotes')
    for handle in handles:
        item.quantities[handle] = 2.0
        item.locations.append((25., 24.))
        item.location_signatures[(handle,(25.,24.))]={'sig-'+handle}
    items = {item.key: item}

    def members(mark):
        return [e for e in doc.modelspace()
                if (tags := cs.read_member(e)) and len(tags) >= 4
                and tags[2].value == mark]

    command = cs.Schedule(document, handles, (0., 0.), items, (),
                          labels=True, reduced_plans=True)
    command.do(document)
    # Ningún código suelto sobre las plantas emplazadas; sí en reducidas.
    assert members(cs.PLAN_LABEL_MARK) == []
    assert len(code_calls) == 2 and all(code_calls)
    plans = members(cs.PLAN_MARK)
    captions = members(cs.PLAN_CAPTION_MARK)
    assert len(plans) == len(captions) == 2
    # Cada planta reducida mide 8 m × 0,4 = 3,2 m de alto: el rótulo
    # del Nivel 1 queda por debajo del Nivel 0 entero, sin montarse.
    caption_y = sorted((e.dxf.insert.y for e in captions), reverse=True)
    assert caption_y[0] - caption_y[1] > 3.2

    # Una generación anterior montada se recoloca al actualizar, y lo
    # dibujado a mano se conserva.
    plans[1].translate(0, caption_y[0] - caption_y[1], 0)
    captions[1].translate(0, caption_y[0] - caption_y[1], 0)
    manual = doc.modelspace().add_line((0, 0), (1, 1))
    previous = [e for e in doc.modelspace() if cs.read_member(e)]
    update = cs.Schedule(document, handles, (0., 0.), items, (),
                         labels=True, reduced_plans=True,
                         previous=(previous, {}), ident=command.ident)
    update.old = None
    for entity in previous:
        doc.modelspace().delete_entity(entity)
    update.do(document)
    captions = members(cs.PLAN_CAPTION_MARK)
    caption_y = sorted((e.dxf.insert.y for e in captions), reverse=True)
    assert len(captions) == 2
    assert caption_y[0] - caption_y[1] > 3.2
    assert members(cs.PLAN_LABEL_MARK) == []
    assert manual.is_alive


def test_plan_names_editable_table_and_captions_match(monkeypatch, tmp_path):
    """Nombre editable: tabla y rótulo coinciden y sobrevive (dev.134)."""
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
    inserts = [doc.modelspace().add_blockref('B', (20, 20)),
               doc.modelspace().add_blockref('B', (20, 40))]
    handles = tuple(e.dxf.handle for e in inserts)
    source_doc = ezdxf.new('R2018')
    source_doc.modelspace().add_line((0, 0), (10, 8))
    document = SimpleNamespace(doc=doc, dirty=False, revision=0,
                               active_layout=None, edit_block=None, path=None)
    # Sin nombres propios, la cabecera sería la referencia con coordenadas.
    monkeypatch.setattr(facade, 'reference_choices',
                        lambda d: [('B (0, 0) [5C]', handles[0]),
                                   ('P (0, 17.25) [62]', handles[1])])
    monkeypatch.setattr(facade, 'read_level_setup', lambda d: None)
    monkeypatch.setattr(cs.xrefs, 'referenced_for_insert',
                        lambda d, e: SimpleNamespace(doc=source_doc), raising=False)
    monkeypatch.setattr(labels, 'add_plan_codes', lambda *a, **k: None)
    space = lambda self, document: document.doc.modelspace()
    monkeypatch.setattr(AddArchitectureTextCommand, 'space', space, raising=False)
    monkeypatch.setattr(cs.Schedule, 'space', space, raising=False)
    monkeypatch.setattr(cs.AddPlanBlock, 'space',
                        lambda self, document: setattr(self,'_space',document.doc.modelspace()) or self._space,
                        raising=False)
    monkeypatch.setattr(cs, 'EraseCommand', lambda entities: None)
    class FakeDim:
        def __init__(self,document,*a,**k): self.dim=None
        def do(self,document):
            self.dim=document.doc.modelspace().add_line((0,0),(0,0))
        def undo(self,document):
            if self.dim is not None and self.dim.is_alive:
                document.doc.modelspace().delete_entity(self.dim)
    monkeypatch.setattr(cs,'add_arch_dimension',
                        lambda document,*a,**k: FakeDim(document))

    item = cs.Item(('B', 'tipo', 1.0), 'Barrotes')
    for handle in handles:
        item.quantities[handle] = 2.0
    items = {item.key: item}
    names = {handles[0]: 'P. baja', handles[1]: 'P. Primera'}
    command = cs.Schedule(document, handles, (0., 0.), items, (),
                          labels=True, reduced_plans=True, plan_names=names)
    command.do(document)

    def captions(drawing):
        return sorted(e.dxf.text for e in drawing.modelspace()
                      if (tags := cs.read_member(e)) and len(tags) >= 4
                      and tags[2].value == cs.PLAN_CAPTION_MARK)
    def summary_texts(drawing):
        texts = []
        for entity in drawing.modelspace().query('INSERT'):
            tags = cs.read_member(entity)
            if tags and len(tags) >= 3 and tags[2].value == cs.SUMMARY_MARK:
                texts.extend(e.dxf.text for e in entity.block().query('TEXT'))
        return texts
    assert captions(doc) == ['P. Primera', 'P. baja']
    assert 'P. baja' in summary_texts(doc)
    assert 'P. Primera' in summary_texts(doc)
    assert not any('(0, 0)' in text for text in summary_texts(doc))

    # Guardar y reabrir: el nombre viaja en los datos de la memoria.
    path = tmp_path / 'maestro.dxf'
    doc.saveas(path)
    reopened = ezdxf.readfile(path)
    title = next(e for e in reopened.modelspace().query('MTEXT')
                 if (tags := cs.read_member(e)) and len(tags) >= 3
                 and tags[2].value not in (cs.PLAN_LABEL_MARK,
                                           cs.PLAN_CAPTION_MARK,
                                           cs.SUMMARY_MARK))
    data = cs.title_data(cs.read_member(title))
    assert data['plan_names'] == names
    assert captions(reopened) == captions(doc)

    # Actualizar sin pasar nombres: se conservan los guardados.
    previous = [e for e in doc.modelspace() if cs.read_member(e)]
    update = cs.Schedule(document, handles, (0., 0.), items, (),
                         labels=True, reduced_plans=True,
                         previous=(previous, {}), ident=command.ident,
                         plan_names=data['plan_names'])
    update.old = None
    for entity in previous:
        doc.modelspace().delete_entity(entity)
    update.do(document)
    assert captions(doc) == ['P. Primera', 'P. baja']
    assert 'P. baja' in summary_texts(doc)


def test_reduced_plan_without_carpentry_selectable_and_orphan_cleaned(monkeypatch, tmp_path):
    """Cubierta sin carpinterías: marco propio y huérfana limpia (dev.135)."""
    from types import SimpleNamespace
    from ezdxf import bbox
    import arquitectura.carpentry_schedule as cs
    import arquitectura.carpentry_sheet_labels as labels
    import arquitectura.facade_setup as facade
    from arquitectura.block_point_pick import _generated_plan, _ordinary_insert
    from arquitectura.textactions import AddArchitectureTextCommand

    doc = ezdxf.new('R2018')
    doc.header['$INSUNITS'] = 6
    # Referencia externa vacía en el maestro, como la cubierta real.
    doc.blocks.new('CUBIERTA')
    insert = doc.modelspace().add_blockref('CUBIERTA', (20, 20))
    source_doc = ezdxf.new('R2018')
    for a, b in (((0, 0), (10, 0)), ((10, 0), (10, 8)),
                 ((10, 8), (0, 8)), ((0, 8), (0, 0))):
        source_doc.modelspace().add_line(a, b)
    document = SimpleNamespace(doc=doc, dirty=False, revision=0,
                               active_layout=None, edit_block=None, path=None)
    monkeypatch.setattr(facade, 'reference_choices',
                        lambda d: [('Cubierta', insert.dxf.handle)])
    monkeypatch.setattr(facade, 'read_level_setup', lambda d: None)
    monkeypatch.setattr(cs.xrefs, 'referenced_for_insert',
                        lambda d, e: SimpleNamespace(doc=source_doc), raising=False)
    monkeypatch.setattr(labels, 'add_plan_codes', lambda *a, **k: None)
    space = lambda self, document: document.doc.modelspace()
    monkeypatch.setattr(AddArchitectureTextCommand, 'space', space, raising=False)
    monkeypatch.setattr(cs.Schedule, 'space', space, raising=False)
    monkeypatch.setattr(cs, 'EraseCommand', lambda entities: None)

    command = cs.Schedule(document, (insert.dxf.handle,), (0., 0.), {}, (),
                          labels=True, reduced_plans=True)
    command.do(document)
    plan = next(e for e in doc.modelspace()
                if (tags := cs.read_member(e)) and len(tags) >= 4
                and tags[2].value == cs.PLAN_MARK)
    # Marco real en el bloque: caja de selección aunque no haya códigos,
    # y el refinado de selección no la rechaza al clicar dentro.
    frame = [e for e in plan.block().query('LINE') if e.dxf.color == 8]
    assert len(frame) == 4
    bounds = bbox.extents((plan,))
    assert bounds.has_data and bounds.size.x > 3.9 and bounds.size.y > 3.1
    assert _generated_plan(plan) and not _ordinary_insert(plan)

    # Con su memoria presente no se limpia nada al abrir.
    assert cs.clean_orphan_reduced_plans(document) == 0
    assert plan.is_alive

    # Alfonso borra la memoria entera menos la reducida y el rótulo,
    # guarda y reabre: la huérfana se limpia sola, lo manual queda.
    manual = doc.modelspace().add_line((0, 0), (1, 1))
    for entity in [e for e in doc.modelspace() if cs.read_member(e)
                   and cs.read_member(e)[2].value not in
                   (cs.PLAN_MARK, cs.PLAN_CAPTION_MARK)]:
        doc.modelspace().delete_entity(entity)
    path = tmp_path / 'maestro.dxf'
    doc.saveas(path)
    reopened = ezdxf.readfile(path)
    reopened_document = SimpleNamespace(doc=reopened)
    assert cs.clean_orphan_reduced_plans(reopened_document) == 2
    assert not [e for e in reopened.modelspace() if cs.read_member(e)]
    assert reopened.entitydb.get(manual.dxf.handle).is_alive


def test_old_caption_scale_suffix_stripped_on_open():
    """«Nivel 1 · ×0,4» de generaciones anteriores pasa a «Nivel 1» (dev.136)."""
    import json
    from types import SimpleNamespace
    import arquitectura.carpentry_schedule as cs

    doc = ezdxf.new('R2018')
    doc.appids.new(cs.APPID)
    space = doc.modelspace()
    title = space.add_mtext('Memoria')
    data = json.dumps({'sources': ['AA']})
    title.set_xdata(cs.APPID, [(1000, 'mem1'), (1000, title.dxf.handle),
                               (1000, data)])
    caption = space.add_text('Nivel 1 · ×0,4')
    caption.set_xdata(cs.APPID, [(1000, 'mem1'), (1000, caption.dxf.handle),
                                 (1000, cs.PLAN_CAPTION_MARK), (1070, 1)])
    sheet_caption = space.add_text('P. baja · ×0,4')
    _mark(sheet_caption, 'caption', 1)
    manual = space.add_text('Nivel 1 · ×0,4')
    document = SimpleNamespace(doc=doc)
    assert cs.clean_orphan_reduced_plans(document) == 2
    assert caption.dxf.text == 'Nivel 1'
    assert sheet_caption.dxf.text == 'P. baja'
    assert manual.dxf.text == 'Nivel 1 · ×0,4'
    assert cs.clean_orphan_reduced_plans(document) == 0
