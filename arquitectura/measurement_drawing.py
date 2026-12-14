# SPDX-License-Identifier: GPL-3.0-or-later
"""Native editable reports, refreshed only on explicit request."""
import json
from core.commands import Command
from . import actions, quantities
from .textactions import AddArchitectureTextCommand, validate_text, _literal_text

APPID='INGECAD_ARQ_MEAS_REPORT'


def record(include_model,handles,count_placements,preferences):
    result={'schema':1,'type':'measurement-report','model':bool(include_model),
            'sources':list(dict.fromkeys(str(h) for h in handles)),
            'placements':bool(count_placements),'preferences':preferences}
    # Native XDATA is limited to 16 KB; the existing architecture tag writer
    # caps the JSON below this. No unbounded project dictionary is introduced.
    try:actions._tags(result)
    except ValueError as exc:raise ValueError('Demasiadas preferencias para un cuadro. Divide las plantas o exporta a CSV.') from exc
    return result


def report_data(entity):
    if entity is None or not getattr(entity,'is_alive',False) or entity.dxftype()!='MTEXT':return None
    if not entity.has_xdata(APPID):return None
    try:
        raw=''.join(t.value for t in entity.get_xdata(APPID) if t.code==1000)
        if len(raw)>14000:return None
        data=json.loads(raw)
        if not isinstance(data,dict) or data.get('schema')!=1 or data.get('type')!='measurement-report':return None
        if type(data.get('model')) is not bool or type(data.get('placements')) is not bool:return None
        if not isinstance(data.get('sources'),list) or not all(isinstance(h,str) and len(h)<=32 for h in data['sources']):return None
        if not isinstance(data.get('preferences'),dict):return None
        return data
    except (ValueError,TypeError,AttributeError,KeyError):return None


class AddMeasurementReportCommand(AddArchitectureTextCommand):
    name='Crear cuadro de mediciones 2D'
    def __init__(self,document,point,text,config,metres_per_unit):
        super().__init__(document,point,text,metres_per_unit=metres_per_unit)
        self.tags=actions._tags(config);self._report_appid=False

    def _release_appid(self,document):
        if self._report_appid and APPID in document.doc.appids:
            if not any(e.has_xdata(APPID) for block in document.doc.blocks for e in block):
                document.doc.appids.remove(APPID)
            self._report_appid=False

    def do(self,document):
        dirty,revision=document.dirty,document.revision
        super().do(document)
        try:
            if APPID not in document.doc.appids:
                document.doc.appids.add(APPID);self._report_appid=True
            self.entity.set_xdata(APPID,self.tags)
        except Exception:
            super().undo(document);self._release_appid(document)
            document.dirty=dirty;document.revision=revision
            raise

    def undo(self,document):
        super().undo(document);self._release_appid(document)


class EditMeasurementReportCommand(Command):
    name='Actualizar cuadro de mediciones 2D'
    needs_regen=True
    touches_blocks=False
    def __init__(self,document,entity,text,config):
        actions._check_modelspace(document)
        self.drawing=document.doc;self.entity=entity;self.space(document)
        self._check(document)
        self.before=(entity.text,tuple(entity.get_xdata(APPID)))
        self.after=(_literal_text(validate_text(text)),tuple(actions._tags(config)))
        self.applied=False

    def _check(self,document):
        if document.doc is not self.drawing or not quantities._on_model(document,self.entity) or report_data(self.entity) is None:
            raise ValueError('El cuadro ya no está disponible en este dibujo.')
        layer=self.entity.dxf.layer
        if layer in document.doc.layers and document.doc.layers.get(layer).is_locked():raise ValueError('La capa del cuadro está bloqueada.')

    def _set(self,document,state):
        self._check(document)
        old_text=self.entity.text;old_tags=tuple(self.entity.get_xdata(APPID))
        try:
            self.entity.set_xdata(APPID,state[1]);self.entity.text=state[0]
        except Exception:
            self.entity.set_xdata(APPID,old_tags);self.entity.text=old_text;raise
        document.dirty=True

    def do(self,document):
        if self.applied:raise ValueError('El cuadro ya está actualizado.')
        self._set(document,self.after);self.applied=True

    def undo(self,document):
        if self.applied:self._set(document,self.before);self.applied=False
