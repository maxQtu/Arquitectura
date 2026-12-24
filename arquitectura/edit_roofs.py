# SPDX-License-Identifier: GPL-3.0-or-later
"""Open and rebuild one catalogue roof using its native plan geometry."""
from .textos import _t
from collections import defaultdict

from core.commands import Command

from .actions import _check_modelspace
from .annotations import unit_factor
from .flatroofactions import AddFlatRoofCommand
from .roof_elevations import APPID, LAYER, _edge, _key, _p, recognize
from .roof_plan import FRAGMENT, SOURCE, line_role
from .roof_plan_detail import APPID as DETAIL_APPID, DETAIL, detail_owner
from .roofactions import AddSlopedRoofCommand, LABEL_LAYER, ROOF_COLOR
from .roofs import _edges


def _label(entity):
    return (entity.dxftype()=='MTEXT' and entity.dxf.layer==LABEL_LAYER
            and entity.text.startswith('TEJA CERAMICA\\PPTE: '))


def _lines(roof):
    g=roof.geometry
    if roof.peto is None:
        yield from ((segment,256) for segment in g.inner_segments)
        yield from ((segment,256) for hole in g.holes for segment in _edges(hole))
        return
    for ring,color in ((g.middle,ROOF_COLOR),(g.inner,8)):
        yield from ((segment,color) for segment in _edges(ring))
    holes=(tuple((ring,color) for rings in g.hole_peto_contours
                 for ring,color in zip(rings,(ROOF_COLOR,ROOF_COLOR,8)))
           if g.hole_peto_contours else tuple((hole,ROOF_COLOR) for hole in g.holes))
    for ring,color in holes:
        yield from ((segment,color) for segment in _edges(ring))


def _parts(roof,lines,labels,details):
    entities=list(roof.outline)
    if not entities:
        return (),False
    expected=list(_lines(roof))
    if roof.peto is None:
        expected.extend((segment,256) for segment in roof.geometry.arrow_segments)
    for (a,b),color in expected:
        candidates=lines.get((_edge(a,b),color),())
        if len(candidates)>1:
            raise ValueError('Hay líneas de cubierta superpuestas. No se puede identificar cuál editar.')
        entities.extend(candidates)
    notes=[]
    if roof.peto is None:
        caption='TEJA CERAMICA\\PPTE: '+format(roof.geometry.slope_percent,'.12g').replace('.',',')+' %'
        for face in roof.geometry.faces:
            candidates=labels.get((_key(face.label_point),caption),())
            if len(candidates)>1:
                raise ValueError('Hay rótulos de cubierta superpuestos.')
            notes.extend(candidates)
    entities.extend(line for edge in roof.outline for line in details.get(edge.dxf.handle,()))
    return tuple(dict.fromkeys((*entities,*notes))),bool(notes)


def _sync(drawing):
    from .axis_scene_dxf import read_scene
    from .roof_plan import sync_roof_plan
    sync_roof_plan(drawing,read_scene(drawing))


class EditRoof(Command):
    name='Modificar cubierta'
    needs_regen=True

    def __init__(self,document,old,replacement):
        _check_modelspace(document)
        self.drawing=document.doc
        self.space(document)
        self.old=old
        self.replacement=replacement
        self.entities=replacement.entities
        # An intelligent roof edit replaces the native outline. Preserve the
        # projection mode, destination and selected-edge signature. Changed
        # selected geometry is deliberately flagged for review at sync.
        from .overhead_projections import RULE_APPID, _roof_marker, read_rule, rule_tags, Rule
        outlines=tuple(e for e in old if _roof_marker(e) in ('SLOPED','FLAT','SELECTED_V1'))
        if outlines and any(e.has_xdata(RULE_APPID) for e in outlines):
            rule=read_rule(outlines)
            if rule!=Rule():
                for e in replacement.outline:e.set_xdata(RULE_APPID,rule_tags(rule))

    def do(self,document):
        if document.doc is not self.drawing or any(
                not e.is_alive or e.dxf.owner!=self._space.block_record_handle for e in self.old):
            raise ValueError('La cubierta ha cambiado.')
        if any(self.drawing.layers.get(e.dxf.layer).is_locked() for e in self.old):
            raise ValueError('La capa de la cubierta o de sus rótulos está bloqueada.')
        removed=[]
        try:
            for entity in self.old:
                self._space.unlink_entity(entity)
                removed.append(entity)
            self.replacement.do(document)
        except Exception:
            for entity in removed:
                self._space.add_entity(entity)
            _sync(self.drawing)
            raise
        self.removed_handles=[entity.dxf.handle for entity in self.old]

    def undo(self,document):
        if document.doc is not self.drawing or any(
                not e.is_alive or e.dxf.get('owner') is not None for e in self.old):
            raise ValueError('No se puede restaurar la cubierta original.')
        self.replacement.undo(document)
        restored=[]
        try:
            for entity in self.old:
                self._space.add_entity(entity)
                restored.append(entity)
            _sync(self.drawing)
        except Exception:
            for entity in reversed(restored):
                self._space.unlink_entity(entity)
            self.replacement.do(document)
            raise
        self.removed_handles=[entity.dxf.handle for entity in self.entities]
        document.dirty=True


def handle_double_click(ctx,document,entity):
    if not (_label(entity) or (entity.dxftype()=='LINE' and entity.dxf.layer==LAYER)):
        return False
    try:
        _check_modelspace(document)
        model=document.doc.modelspace()
        role=line_role(entity)
        if len(role)==2 and role[0]==FRAGMENT:
            entity=document.doc.entitydb.get(role[1])
            if entity is None:
                return False
        anchor=detail_owner(entity)
        if anchor is not None:
            entity=document.doc.entitydb.get(anchor)
            if entity is None:
                return False
        roofs=tuple(roof for roof in recognize(model,identify=True) if roof.outline)
        if not roofs:
            return False
        lines=defaultdict(list)
        details=defaultdict(list)
        for line in model.query('LINE'):
            if line.has_xdata(DETAIL_APPID):
                if line_role(line)[:1]!=(FRAGMENT,):
                    details[detail_owner(line)].append(line)
                continue
            if (line.dxf.layer==LAYER and not line.has_xdata(APPID)
                    and (not line.dxf.invisible or line_role(line)==(SOURCE,))
                    and line_role(line)[:1]!=(FRAGMENT,)):
                lines[_edge(_p(line.dxf.start),_p(line.dxf.end)),line.dxf.color].append(line)
        labels=defaultdict(list)
        for note in model.query('MTEXT'):
            if _label(note):
                labels[_key(_p(note.dxf.insert)),note.text].append(note)
        matched=[]
        for roof in roofs:
            # Check membership before resolving any ambiguity in unrelated roofs.
            if entity not in roof.outline:
                if _label(entity):
                    if not any(_key(_p(entity.dxf.insert))==_key(f.label_point)
                               for f in getattr(roof.geometry,'faces',())):
                        continue
                elif not any(_edge(_p(entity.dxf.start),_p(entity.dxf.end))==_edge(*segment)
                             for segment in roof.geometry.segments+getattr(roof.geometry,'arrow_segments',())):
                    continue
            parts,annotations=_parts(roof,lines,labels,details)
            if entity in parts:
                matched.append((roof,parts,annotations))
        if not matched:
            return False
        if len(matched)!=1:
            raise ValueError('Selecciona un alero exterior de la cubierta que deseas editar.')
        _dialog(ctx,document,*matched[0])
    except (ValueError,KeyError,TypeError,ArithmeticError) as exc:
        ctx.echo(_t(str(exc)))
    return True


def _dialog(ctx,document,roof,parts,annotations):
    from PySide6.QtWidgets import QCheckBox,QDialog,QDialogButtonBox,QDoubleSpinBox,QFormLayout,QMessageBox,QComboBox,QLabel
    from .plugin_hooks import is_locked_by_architecture

    if any(is_locked_by_architecture(e) or document.doc.layers.get(e.dxf.layer).is_locked() for e in parts):
        return
    g=roof.geometry
    factor=unit_factor(document)
    tags=tuple(roof.outline[0].get_xdata(APPID))
    plan_saved=any(tag.code==1000 and tag.value==DETAIL for tag in tags)
    finish='pattern' if roof.tile_pattern else 'lines' if roof.tile_hatch else 'none'
    if plan_saved:
        factor=next((tags[i+1].value for i,tag in enumerate(tags[:-1])
                     if tag.code==1000 and tag.value==DETAIL and tags[i+1].code==1040),factor)
    dialog=QDialog(ctx.host)
    dialog.setWindowTitle(_t('Modificar cubierta'))
    form=QFormLayout(dialog)
    fields={}

    def number(key,label,value,low,high):
        spin=QDoubleSpinBox(dialog)
        spin.setDecimals(3)
        spin.setRange(min(low,value),max(high,value))
        spin.setSingleStep(.05)
        spin.setValue(value)
        form.addRow(_t(label),spin)
        fields[key]=(spin,spin.value(),value)

    if roof.peto is not None:
        number('peto_m','Altura del peto (m)',roof.peto*factor,0.,5.)
    else:
        number('slope_percent','Pendiente (%)',g.slope_percent,.1,300.)
        number('overhang','Vuelo (m)',g.overhang*factor,0.,10.)
        number('inclined_slab_m','Espesor del forjado inclinado (m)',roof.inclined_slab_m,0.,2.)
        support=QComboBox(dialog)
        support.addItem(_t('Suelo de esta planta (cubierta del nivel inferior)'),'floor')
        support.addItem(_t('Sobre los muros de esta planta (cubierta superior)'),'ceiling')
        support.setCurrentIndex(max(0,support.findData(roof.level_mode)))
        form.addRow(_t('Apoyo en XREF de planta'),support)
        number('level_offset_m','Desfase vertical adicional (m)',roof.level_offset_m,-100.,100.)
        note=QLabel(_t('La XREF final de cubierta conserva la cota configurada del nivel.'))
        note.setWordWrap(True); form.addRow(note)
        labels=QCheckBox(dialog)
        labels.setChecked(annotations)
        form.addRow(_t('Flechas y rótulos de pendiente'),labels)
        hatch=QComboBox(dialog)
        hatch.addItem(_t('Sin representación de tejas'),'none')
        hatch.addItem(_t('Rayado de tejas'),'lines')
        hatch.addItem(_t('Sombreado con patrón de teja'),'pattern')
        hatch.setCurrentIndex(hatch.findData(finish))
        form.addRow(_t('Representación de tejas'),hatch)
    buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel,dialog)
    buttons.button(QDialogButtonBox.Ok).setText(_t('Aceptar'))
    buttons.button(QDialogButtonBox.Cancel).setText(_t('Cancelar'))
    form.addRow(buttons)

    def accept():
        if ctx.document is not document:
            dialog.reject()
            return
        values={key:spin.value() if spin.value()!=shown else original
                for key,(spin,shown,original) in fields.items()}
        changed=any(values[key]!=original for key,(_,_,original) in fields.items())
        try:
            if roof.peto is not None:
                if changed:
                    replacement=AddFlatRoofCommand(document,g.points,metres_per_unit=factor,holes=g.holes,**values)
                    ctx.execute(EditRoof(document,parts,replacement))
            elif changed or support.currentData()!=roof.level_mode or labels.isChecked()!=annotations or hatch.currentData()!=finish or not plan_saved:
                values['level_mode']=support.currentData()
                values['overhang']/=factor
                direction=g.faces[-1 if roof.roof_type==3 else 0].outward if roof.roof_type!=4 else None
                replacement=AddSlopedRoofCommand(document,g.points,metres_per_unit=factor,roof_type=roof.roof_type,
                                                  direction=direction,holes=g.holes,annotations=labels.isChecked(),
                                                  hatch=hatch.currentData()!='none',tile_pattern=hatch.currentData()=='pattern',**values)
                ctx.execute(EditRoof(document,parts,replacement))
        except (ValueError,TypeError,ArithmeticError) as exc:
            QMessageBox.warning(dialog,_t('Modificar cubierta'),_t(str(exc)))
            return
        dialog.accept()

    buttons.accepted.connect(accept)
    buttons.rejected.connect(dialog.reject)
    dialog.exec()
