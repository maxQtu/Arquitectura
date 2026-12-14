# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations
import copy
from core.commands import Command
from core import actions as cad_actions
from .dimensions import APPID, dimension_data, _payload

_ALLOWED=('DIMENSION','ARC_DIMENSION')

def _validate(document,entity,editable=False):
    if entity is None or not getattr(entity,'is_alive',False) or entity.dxftype() not in _ALLOWED:
        raise ValueError('Select a dimension.')
    if entity.doc is not document.doc:
        raise ValueError('Select a dimension in the current drawing.')
    layer=entity.dxf.get('layer','0')
    if editable and layer in document.doc.layers and document.doc.layers.get(layer).is_locked():
        raise ValueError('The destination dimension is on a locked layer.')

def _state(entity):
    return (copy.deepcopy(entity.dxf.all_existing_dxf_attribs()), copy.deepcopy(entity.xdata),
            copy.deepcopy(entity.override().dimstyle_attribs))

def _restore(document,entity,state):
    attrs,xdata,overrides=state
    keep={'handle','owner','geometry','defpoint','defpoint2','defpoint3','defpoint4','defpoint5','text_midpoint','insert'}
    # Preserve target geometry/measurement defining points while restoring formatting attrs.
    current={k:copy.deepcopy(entity.dxf.get(k)) for k in keep if entity.dxf.hasattr(k)}
    for k in tuple(entity.dxf.all_existing_dxf_attribs()):
        if k not in attrs and k not in keep: entity.dxf.discard(k)
    for k,v in attrs.items():
        if k not in keep: entity.dxf.set(k,copy.deepcopy(v))
    for k,v in current.items(): entity.dxf.set(k,v)
    entity.xdata=copy.deepcopy(xdata)
    entity.set_acad_dstyle(copy.deepcopy(overrides))
    cad_actions.rerender_dimension(document,entity)

class MatchDimensionCommand(Command):
    name='ARQIGUALARCOTA'; needs_regen=True
    def __init__(self,document,source,target):
        if source is target: raise ValueError('Select a different destination dimension.')
        _validate(document,source); _validate(document,target,True)
        self.document=document; self.source=source; self.target=target
        self.before=_state(target); self.after=None; self.applied=False
    def do(self,document):
        if document is not self.document: raise ValueError('The drawing changed; select the dimensions again.')
        _validate(document,self.source); _validate(document,self.target,True)
        if self.after is None:
            srcattrs=copy.deepcopy(self.source.dxf.all_existing_dxf_attribs())
            # Formatting entity attrs only; defining geometry stays target-owned.
            for key in ('layer','color','true_color','linetype','lineweight','dimstyle'):
                if key in srcattrs: self.target.dxf.set(key,copy.deepcopy(srcattrs[key]))
                elif self.target.dxf.is_supported(key): self.target.dxf.discard(key)
            self.target.set_acad_dstyle(copy.deepcopy(self.source.override().dimstyle_attribs))
            # Copy only the Architecture text-size choice; keep target kind and associations.
            src_data=dimension_data(self.source)
            dst_data=dimension_data(self.target)
            if src_data and dst_data:
                dst_data=dict(dst_data)
                for key in ('text_type','paper_mm'):
                    if key in src_data: dst_data[key]=copy.deepcopy(src_data[key])
                self.target.set_xdata(APPID,_payload(dst_data, self.target.get_xdata(APPID)))
            cad_actions.rerender_dimension(document,self.target)
            self.after=_state(self.target)
        else:
            _restore(document,self.target,self.after)
        self.applied=True; document.dirty=True
    def undo(self,document):
        if not self.applied:return
        _restore(document,self.target,self.before); self.applied=False; document.dirty=True

def match_dimension(document,source,target): return MatchDimensionCommand(document,source,target)
